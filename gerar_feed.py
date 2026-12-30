#!/usr/bin/env python3
"""Convert the public Loja Integrada Google Merchant XML into an OpenAI discovery feed."""
import argparse, collections, concurrent.futures, csv, gzip, html, json, re, sys
import urllib.request, urllib.parse, xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from datetime import datetime, timezone

SOURCE = "https://www.soldigital.com.br/xml/620da/googlemerchant.xml"
NS = {"g":"http://base.google.com/ns/1.0"}
REQUIRED = ("item_id","title","description","url","brand","seller_name","image_url","availability","price","target_countries")
STOCK = {"in stock":"in_stock","out of stock":"out_of_stock","preorder":"pre_order","pre order":"pre_order","backorder":"backorder","back order":"backorder"}
HEADERS={"User-Agent":"SolDigital-ProductFeed/1.0 (+https://www.soldigital.com.br/)"}
def fetch(url):
    req=urllib.request.Request(url,headers=HEADERS)
    with urllib.request.urlopen(req,timeout=40) as r:
        return r.read(15_000_001)
def val(item,key):
    return (item.findtext(key,"",NS) or "").strip()
def plain(s):
    return " ".join(html.unescape(s).split())
def money(s):
    m=re.fullmatch(r"\s*(\d+(?:\.\d{1,2})?)\s+BRL\s*",s)
    if not m: raise ValueError("invalid BRL price")
    p=Decimal(m.group(1))
    if p<=0: raise ValueError("nonpositive price")
    return f"{p:.2f} BRL"
def gtin_ok(s):
    return bool(re.fullmatch(r"(?:\d{8}|\d{12}|\d{13}|\d{14})",s)) and (sum(int(n)*(3 if k%2==0 else 1) for k,n in enumerate(reversed(s[:-1])))+int(s[-1]))%10==0
def public_url(s,product=False):
    p=urllib.parse.urlsplit(s)
    if p.scheme!="https" or not p.hostname or p.username or p.password: raise ValueError("invalid HTTPS URL")
    if product and p.hostname not in {"www.soldigital.com.br","soldigital.com.br"}: raise ValueError("outside storefront")
    if product:
        q=[(k,v) for k,v in urllib.parse.parse_qsl(p.query,keep_blank_values=True) if not k.lower().startswith("utm_")]
        q.extend([("utm_source","chatgpt"),("utm_medium","product_feed"),("utm_campaign","chatgpt_shopping")])
        return urllib.parse.urlunsplit((p.scheme,p.netloc,p.path,urllib.parse.urlencode(q),""))
    return s
def parent_url(s):
    p=urllib.parse.urlsplit(s)
    return urllib.parse.urlunsplit((p.scheme,p.netloc,p.path,"",""))
class VariantParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.options={}; self.skus={}
    def handle_starttag(self,tag,attrs):
        a=dict(attrs); classes=a.get("class","").split(); ident=a.get("data-variacao-id","")
        if "atributo-item" in classes and ident and a.get("data-grade-nome") and a.get("data-variacao-nome"):
            self.options[ident]=(plain(a["data-grade-nome"]),plain(a["data-variacao-nome"]))
        if "acoes-produto" in classes and ident:
            for c in classes:
                if c.startswith("SKU-"): self.skus[c[4:]]=ident
def verify_variant_group(group, items):
    links={parent_url(val(x,"link")) for x in items}
    if len(links)!=1: raise ValueError(f"{group}: inconsistent parent URLs")
    p=VariantParser(); p.feed(fetch(next(iter(links))).decode("utf-8","replace"))
    result={}
    for item in items:
        sku=val(item,"g:id")
        ident=p.skus.get(sku)
        if not ident or ident not in p.options: raise ValueError(f"{group}: unresolved variant {sku}")
        result[sku]=dict([p.options[ident]])
    if len({json.dumps(v,sort_keys=True,ensure_ascii=False) for v in result.values()})!=len(items): raise ValueError(f"{group}: duplicate options")
    if len({tuple(x.keys()) for x in result.values()})!=1: raise ValueError(f"{group}: inconsistent option names")
    return result
def convert(xml_bytes):
    if len(xml_bytes)>15_000_000: raise ValueError("XML exceeds safety limit")
    root=ET.fromstring(xml_bytes); items=root.findall("./channel/item")
    if not items or len(items)<100: raise ValueError(f"Refusing suspiciously incomplete snapshot ({len(items)} items)")
    ids=[val(x,"g:id") for x in items]
    if not all(ids) or len(ids)!=len(set(ids)): raise ValueError("Empty or duplicate item_id")
    gtin_counts=collections.Counter(val(x,"g:gtin") for x in items if val(x,"g:gtin"))
    groups=collections.defaultdict(list)
    for item in items:
        group=val(item,"g:item_group_id")
        if group:groups[group].append(item)
    variant_data={}; group_errors={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(verify_variant_group,g,v):g for g,v in groups.items()}
        for fut in concurrent.futures.as_completed(jobs):
            group=jobs[fut]
            try:variant_data.update(fut.result())
            except Exception as e:group_errors[group]=str(e)
    rows=[]; excluded=[]; brand_filled=[]; gtin_omitted=[]; sale_omitted=[]
    for item in items:
        sku=val(item,"g:id")
        try:
            title,desc,brand=map(plain,(val(item,"title"),val(item,"description"),val(item,"g:brand")))
            if not brand:
                # Brand is explicitly printed in the source title, not inferred from SKU.
                if re.search(r"\bmargirius\b",title,re.I):
                    brand="MarGirius";brand_filled.append(sku)
                else: raise ValueError("missing brand")
            group=val(item,"g:item_group_id")
            if group and group in group_errors: raise ValueError(group_errors[group])
            if group:
                opts=variant_data[sku]
                for name,value in opts.items():
                    if not title.lower().endswith(value.lower()):title += f" - {name}: {value}"
                desc += " Variante selecionada: "+", ".join(f"{k}: {v}" for k,v in opts.items())+"."
            row={"item_id":sku,"title":title,"description":desc,"url":public_url(val(item,"link"),True),"brand":brand,"seller_name":"Sol Digital","image_url":public_url(val(item,"g:image_link")),"availability":STOCK[val(item,"g:availability").lower()],"price":money(val(item,"g:price")),"target_countries":["BR"],"seller_url":"https://www.soldigital.com.br/","condition":"new","is_eligible_search":True,"is_eligible_checkout":False}
            if group:
                if group==sku:raise ValueError("group id equals item id")
                urlparts=urllib.parse.urlsplit(row["url"])
                q=dict(urllib.parse.parse_qsl(urlparts.query))
                if q.get("sku")!=sku:raise ValueError("variant URL does not select SKU")
                row.update(group_id=group,listing_has_variations=True,variant_dict=variant_data[sku])
            sale=val(item,"g:sale_price")
            if sale:
                try:
                    formatted=money(sale)
                    if Decimal(formatted.split()[0])<Decimal(row["price"].split()[0]):row["sale_price"]=formatted
                    else:sale_omitted.append(sku)
                except ValueError:sale_omitted.append(sku)
            gtin=val(item,"g:gtin")
            if gtin:
                if gtin_ok(gtin) and gtin_counts[gtin]==1 and val(item,"g:identifier_exists").lower()!="false":row["gtin"]=gtin
                else:gtin_omitted.append({"sku":sku,"gtin":gtin,"reason":"duplicate/invalid/unassigned"})
            mpn=val(item,"g:mpn")
            if mpn:row["mpn"]=mpn
            category=plain(val(item,"g:product_type"))
            if category:row["product_category"]=category
            if not all(row.get(key) for key in REQUIRED):raise ValueError("missing required field")
            rows.append(row)
        except (ValueError,KeyError,InvalidOperation) as exc:excluded.append({"sku":sku,"reason":str(exc)})
    # Fail closed for incomplete variant groups and for a large regression.
    badgroups={val(i,"g:item_group_id") for i in items if val(i,"g:id") in {x["sku"] for x in excluded} and val(i,"g:item_group_id")}
    if badgroups:
        for r in rows:
            if r.get("group_id") in badgroups:excluded.append({"sku":r["item_id"],"reason":"incomplete variant group"})
        rows=[r for r in rows if r.get("group_id") not in badgroups]
    if len(rows)<len(items)*.90:raise ValueError(f"Refusing partial snapshot: {len(rows)}/{len(items)}")
    rows.sort(key=lambda r:r["item_id"])
    stats={"generated_at":datetime.now(timezone.utc).isoformat(),"source":SOURCE,"input_items":len(items),"output_items":len(rows),"availability":dict(collections.Counter(r["availability"] for r in rows)),"brands":dict(collections.Counter(r["brand"] for r in rows)),"variant_groups":len({r.get("group_id") for r in rows if r.get("group_id")}),"variant_items":sum("group_id" in r for r in rows),"promotional_items":sum("sale_price" in r for r in rows),"brand_from_explicit_title":brand_filled,"omitted_gtin":gtin_omitted,"omitted_sale_price":sale_omitted,"excluded_items":excluded}
    return rows,stats
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--output",type=Path,default=Path(__file__).resolve().parent);ap.add_argument("--input-xml",type=Path);a=ap.parse_args()
    rows,stats=convert(a.input_xml.read_bytes() if a.input_xml else fetch(SOURCE))
    a.output.mkdir(parents=True,exist_ok=True)
    raw="".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in rows).encode("utf-8")
    gz=a.output/"soldigital-openai.jsonl.gz"; tmp=gz.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(raw,mtime=0))
    assert len(gzip.decompress(tmp.read_bytes()).splitlines())==len(rows)
    tmp.replace(gz)
    columns=list(REQUIRED)+sorted(set().union(*(r.keys() for r in rows))-set(REQUIRED))
    with (a.output/"soldigital-openai-revisao.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=columns);writer.writeheader()
        for row in rows:writer.writerow({k:json.dumps(v,ensure_ascii=False,separators=(",",":")) if isinstance(v,(dict,list,bool)) else v for k,v in row.items()})
    (a.output/"validacao.json").write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(stats,ensure_ascii=False,indent=2))
if __name__=="__main__":main()

