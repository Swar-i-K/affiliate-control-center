"""Summer Section YouTube SEO engine. Generates review-ready metadata; never publishes or edits videos."""
from __future__ import annotations
import argparse, json, os, re
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import requests, yaml

YOUTUBE_API="https://www.googleapis.com/youtube/v3"
GROQ_API="https://api.groq.com/openai/v1/chat/completions"
BRAVE_API="https://api.search.brave.com/res/v1/web/search"
HEADERS={"User-Agent":"SummerSectionYouTubeSEO/1.0"}

def video_id_from_url(url: str) -> str:
    p=urlparse(url.strip()); host=(p.hostname or "").lower()
    if host in {"youtu.be","www.youtu.be"}: vid=p.path.strip("/").split("/")[0]
    elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        if p.path=="/watch": vid=parse_qs(p.query).get("v",[""])[0]
        else:
            parts=[x for x in p.path.split("/") if x]
            vid=parts[1] if len(parts)>1 and parts[0] in {"shorts","embed","live"} else ""
    else: vid=""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}",vid or ""): raise ValueError("Enter a valid YouTube video URL.")
    return vid

def public_video_data(url: str) -> dict:
    vid=video_id_from_url(url); canonical=f"https://www.youtube.com/watch?v={vid}"
    r=requests.get("https://www.youtube.com/oembed",params={"url":canonical,"format":"json"},headers=HEADERS,timeout=20); r.raise_for_status()
    o=r.json(); data={"video_id":vid,"url":canonical,"title":o.get("title",""),"channel":o.get("author_name",""),"thumbnail":o.get("thumbnail_url","")}
    key=os.getenv("YOUTUBE_API_KEY")
    if key:
        r=requests.get(f"{YOUTUBE_API}/videos",params={"part":"snippet,statistics,contentDetails","id":vid,"key":key},timeout=20); r.raise_for_status()
        items=r.json().get("items",[])
        if items:
            item=items[0]; sn=item.get("snippet",{})
            data.update({"title":sn.get("title",data["title"]),"description":sn.get("description",""),"tags":sn.get("tags",[]),"published_at":sn.get("publishedAt",""),"statistics":item.get("statistics",{}),"duration":item.get("contentDetails",{}).get("duration","")})
    return data

def load_project(project: Path) -> dict:
    facts={}; script=""; description=""
    fp=project/"facts.yaml"
    if fp.exists(): facts=yaml.safe_load(fp.read_text(encoding="utf-8")) or {}
    for candidate in (project/"script_used.md",project/"out"/"script_used.md",project/"script.md",project/"out"/"script.md"):
        if candidate.exists(): script=candidate.read_text(encoding="utf-8"); break
    for candidate in (project/"description.txt",project/"out"/"description.txt"):
        if candidate.exists(): description=candidate.read_text(encoding="utf-8"); break
    if not script and not facts: raise ValueError(f"No facts.yaml or script found in {project}")
    return {"facts":facts,"script":script,"description":description,"product_name":facts.get("product_name",facts.get("name",""))}

def extract_terms(text: str, limit: int=12) -> list[str]:
    stop={"this","that","with","from","your","about","what","when","where","which","their","they","them","have","will","into","than","then","also","only","more","some","very","best","video","product"}
    words=re.findall(r"[a-zA-Z][a-zA-Z0-9'-]{2,}",text.lower()); counts={}
    for w in words:
        if w not in stop: counts[w]=counts.get(w,0)+1
    return [w for w,_ in sorted(counts.items(),key=lambda x:(-x[1],x[0]))[:limit]]

def build_candidates(title: str, transcript: str, product: str) -> list[str]:
    base=product or re.sub(r"^(best|top)\s+","",title,flags=re.I).split(":")[0].split("|")[0].strip()
    terms=[f"best {base}".strip(),f"{base} review".strip(),f"{base} comparison".strip(),f"which {base} should I buy".strip(),f"how to choose {base}".strip(),f"{base} buying guide".strip(),f"{base} pros and cons".strip()]
    if transcript:
        words=extract_terms(transcript,8); terms += [f"how to {x}" for x in words[:3]]+[f"best {x}" for x in words[3:6]]
    seen=set(); out=[]
    for x in terms:
        if x and x.lower() not in seen: seen.add(x.lower()); out.append(x)
    return out[:12]

def research_queries(keywords: list[str]) -> list[dict]:
    key=os.getenv("BRAVE_SEARCH_API_KEY"); results=[]
    for q in keywords[:5]:
        if not key:
            results.append({"query":q,"status":"not_checked","note":"BRAVE_SEARCH_API_KEY not configured; no live search evidence."}); continue
        try:
            r=requests.get(BRAVE_API,params={"q":q,"count":5,"country":"US","search_lang":"en"},headers={"X-Subscription-Token":key,"Accept":"application/json"},timeout=20); r.raise_for_status()
            rows=r.json().get("web",{}).get("results",[])
            results.append({"query":q,"status":"checked","results":[{"title":x.get("title",""),"url":x.get("url",""),"snippet":x.get("description","")} for x in rows]})
        except Exception as exc: results.append({"query":q,"status":"error","note":str(exc)})
    return results

def youtube_search_sample(query: str) -> dict:
    key=os.getenv("YOUTUBE_API_KEY")
    if not key: return {"status":"not_checked","note":"YOUTUBE_API_KEY not configured; YouTube competitor sample unavailable."}
    try:
        # One US relevance search per run (100 quota units); this is a sample, not a full competition score.
        r=requests.get(f"{YOUTUBE_API}/search",params={"part":"snippet","type":"video","q":query,"regionCode":"US","relevanceLanguage":"en","maxResults":5,"safeSearch":"moderate","key":key},timeout=20)
        r.raise_for_status()
        items=r.json().get("items",[])
        return {"status":"checked","query":query,"results":[
            {"title":x.get("snippet",{}).get("title",""),
             "channel":x.get("snippet",{}).get("channelTitle",""),
             "published_at":x.get("snippet",{}).get("publishedAt",""),
             "url":"https://www.youtube.com/watch?v="+x.get("id",{}).get("videoId","")}
            for x in items if x.get("id",{}).get("videoId")
        ]}
    except Exception as exc: return {"status":"error","note":str(exc)}

def llm_package(context: dict,candidates: list[str],transcript: str) -> dict|None:
    key=os.getenv("GROQ_API_KEY")
    if not key: return None
    prompt={"brand":"Summer Section","audience":"United States, English-speaking buyers researching products","video_context":context,"transcript_excerpt":transcript[:12000],"candidate_queries":candidates,
    "requirements":["Return JSON only: primary_keyword, secondary_keywords, titles (exactly 3), description_intro, tags (array), hashtags (array), thumbnail_text (array).","Only use claims and products supported by context.","Prioritize buying questions, problem-solving searches and comparisons.","Never invent search volume, keyword difficulty, sales, ratings, prices, testing or product features.","Titles accurately describe the video and stay under 100 characters.","Description intro is natural and concise.","Tags are relevant; joined length <=500 characters.","Use 3-5 relevant hashtags. No hashtags in titles.","Never remove, rewrite or invent affiliate links or disclosure text."]}
    try:
        r=requests.post(GROQ_API,headers={"Authorization":f"Bearer {key}"},json={"model":os.getenv("YOUTUBE_SEO_MODEL","llama-3.3-70b-versatile"),"temperature":0.2,"response_format":{"type":"json_object"},"messages":[{"role":"system","content":"You are a meticulous US YouTube SEO editor. Return valid JSON."},{"role":"user","content":json.dumps(prompt,ensure_ascii=False)}]},timeout=60)
        r.raise_for_status(); return json.loads(r.json()["choices"][0]["message"]["content"])
    except Exception as exc:
        print(f"WARNING: AI metadata unavailable; using safe fallback: {exc}"); return None

def fallback_package(context: dict,candidates: list[str]) -> dict:
    title=context.get("title") or context.get("product_name") or "Product Review"; primary=candidates[0] if candidates else title
    clean=re.sub(r"\s+"," ",title).strip()
    return {"primary_keyword":primary,"secondary_keywords":candidates[1:8],"titles":[clean[:97],f"{clean[:78]}: What Buyers Should Know",f"{clean[:78]} | Review & Buying Guide"],"description_intro":f"In this video, we examine {clean} and the key details buyers should consider.","tags":[primary,f"{context.get('product_name') or clean} review","product review","buying guide","product comparison"],"hashtags":["#ProductReview","#BuyingGuide","#ProductComparison"],"thumbnail_text":["Worth Buying?","Before You Buy"]}

def make_package(context: dict,transcript: str,source_description: str="") -> dict:
    candidates=build_candidates(context.get("title",""),transcript,context.get("product_name",""))
    evidence=research_queries(candidates); fallback=fallback_package(context,candidates)
    generated=llm_package(context,candidates,transcript) or fallback
    if not isinstance(generated,dict): generated=fallback
    for field in ("secondary_keywords","titles","tags","hashtags","thumbnail_text"):
        if not isinstance(generated.get(field),list): generated[field]=fallback[field]
    if not generated["titles"]: generated["titles"]=fallback["titles"]
    while len(generated["titles"])<3: generated["titles"].append(fallback["titles"][len(generated["titles"])])
    if not isinstance(generated.get("primary_keyword"),str) or not generated["primary_keyword"]:
        generated["primary_keyword"]=fallback["primary_keyword"]
    if not isinstance(generated.get("description_intro"),str) or not generated["description_intro"].strip():
        generated["description_intro"]=fallback["description_intro"]
    generated["youtube_search_sample"]=youtube_search_sample(generated.get("primary_keyword") or candidates[0])
    tags=[]
    for raw in generated.get("tags",[]):
        tag=str(raw).strip().lstrip("#")
        if tag and tag.lower() not in {x.lower() for x in tags}: tags.append(tag)
    safe=[]
    def tag_cost(items):
        return sum(len(x)+(2 if " " in x else 0) for x in items)+max(0,len(items)-1)
    for tag in tags:
        if tag_cost(safe+[tag])<=490: safe.append(tag)
    generated["tags"]=safe; generated["tag_characters"]=tag_cost(safe)
    generated["titles"]=[str(x).strip()[:100] for x in generated.get("titles",[])[:3]]
    generated["existing_description_retrieved"]=bool(source_description.strip())
    generated["hashtags"]=["#"+str(x).lstrip("#") for x in generated.get("hashtags",[])[:5]]
    generated["keyword_candidates"]=candidates; generated["research_evidence"]=evidence
    lower=[x.lower() for x in candidates]
    generated["keyword_groups"]={
        "buying_questions":[q for q in candidates if any(k in q.lower() for k in ("best ","which ","should i buy","buying guide","pros and cons"))],
        "problem_solving":[q for q in candidates if any(k in q.lower() for k in ("how to","how do","how can","stop ","fix ","without "))],
        "comparisons":[q for q in candidates if "comparison" in q.lower() or " vs " in q.lower()],
        "product_specific":[q for q in candidates if "review" in q.lower() or context.get("product_name","").lower() in q.lower()]
    }
    generated["metrics_note"]="No search volume or keyword-difficulty metrics are asserted. Search result presence is not search-volume evidence."
    intro=generated.get("description_intro","").strip()
    original=source_description.strip()
    if original:
        # Keep the original first line (often the affiliate disclosure) first.
        lines=original.splitlines()
        if len(lines)>1:
            generated["description"]="\n".join([lines[0],"",intro,""]+lines[1:]).strip()
        else:
            generated["description"]="\n\n".join([original,intro]).strip()
    else:
        generated["description"]=intro
    return generated

def write_outputs(out: Path,package: dict,source: str,transcript_supplied: bool) -> None:
    out.mkdir(parents=True,exist_ok=True)
    (out/"seo_package.json").write_text(json.dumps(package,indent=2,ensure_ascii=False),encoding="utf-8")
    (out/"title_options.txt").write_text("\n".join(f"{i+1}. {x}" for i,x in enumerate(package.get("titles",[])))+"\n",encoding="utf-8")
    (out/"description_suggestion.txt").write_text(package.get("description","")+"\n",encoding="utf-8")
    (out/"tags.txt").write_text(", ".join(package.get("tags",[]))+"\n",encoding="utf-8")
    (out/"hashtags.txt").write_text(" ".join(package.get("hashtags",[]))+"\n",encoding="utf-8")
    (out/"thumbnail_text.txt").write_text("\n".join(package.get("thumbnail_text",[]))+"\n",encoding="utf-8")
    lines=["# Summer Section YouTube SEO report","",f"- Source: {source}","- Audience: United States (English)","- Transcript supplied: "+("yes" if transcript_supplied else "no"),f"- Primary keyword: {package.get('primary_keyword','Not generated')}",f"- Tag length: {package.get('tag_characters',0)}/500 characters","","## Secondary keywords"]
    lines += [f"- {x}" for x in package.get("secondary_keywords",[])]
    lines += ["", "## Search-intent groups"]
    for group, queries in package.get("keyword_groups",{}).items():
        lines.append(f"### {group.replace('_',' ').title()}")
        lines.extend([f"- {q}" for q in queries] or ["- No candidates classified"])
    lines += ["", "- Existing/source description retrieved: " + ("yes" if package.get("existing_description_retrieved") else "no"), "## Keyword evidence", package["metrics_note"]]
    sample=package.get("youtube_search_sample",{})
    lines += ["", "## YouTube search sample", f"Status: {sample.get('status','not_checked')}", sample.get("note","Top relevance-ranked results are a small sample, not a competition score.")]
    for row in sample.get("results",[]):
        lines.append(f"- [{row['title']}]({row['url']}) — {row['channel']} ({row['published_at']})")
    for item in package.get("research_evidence",[]):
        lines += [f"\n### {item['query']} — {item['status']}"]
        if item.get("note"): lines.append(item["note"])
        for row in item.get("results",[]): lines.append(f"- [{row['title']}]({row['url']}) — {row['snippet']}")
    lines += ["","## Review checklist","- Confirm the primary keyword matches the actual spoken content.","- Verify product names and claims against approved research / facts.yaml.","- Preserve original affiliate links and disclosure text.","- Do not invent chapter timestamps; use the video timeline.","- Existing-video mode produces suggestions only; it does not update YouTube.","- If the original description was not retrieved, do not replace the live description with this suggestion; preserve its affiliate links and disclosure."]
    (out/"SEO_REPORT.md").write_text("\n".join(lines)+"\n",encoding="utf-8")

def main() -> None:
    p=argparse.ArgumentParser(description="Generate Summer Section YouTube SEO assets.")
    p.add_argument("--mode",choices=["existing","project"],required=True); p.add_argument("--url",default="")
    p.add_argument("--project",default=""); p.add_argument("--transcript",default=""); p.add_argument("--transcript-file",default=""); p.add_argument("--out",default="")
    a=p.parse_args(); transcript=a.transcript
    if a.transcript_file: transcript += "\n"+Path(a.transcript_file).read_text(encoding="utf-8")
    if a.mode=="existing":
        if not a.url: p.error("--url is required in existing mode")
        context=public_video_data(a.url); source=context["url"]; source_description=context.get("description","")
        default_out=Path("output")/f"youtube-seo-{context['video_id']}"
    else:
        if not a.project: p.error("--project is required in project mode")
        project=Path(a.project); loaded=load_project(project); script=loaded["script"]
        context={"title":"","product_name":loaded["product_name"],"facts":loaded["facts"],"script":script[:18000]}
        match=re.search(r"(?im)^(?:#\s*)?(?:title|video title)\s*:\s*(.+)$",script)
        if match: context["title"]=match.group(1).strip()
        context["title"]=context["title"] or context["product_name"] or "Summer Section Product Review"
        source_description=loaded["description"]; transcript=transcript or script; source=str(project)
        default_out=project/"out"/"youtube-seo"
    package=make_package(context,transcript,source_description)
    out=Path(a.out) if a.out else default_out
    write_outputs(out,package,source,bool(transcript.strip()))
    print(f"YouTube SEO package written to {out}")

if __name__=="__main__": main()
