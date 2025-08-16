from __future__ import annotations
import asyncio
import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
import httpx
from bs4 import BeautifulSoup
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, HttpUrl, Field
from slugify import slugify
import tldextract
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.orm import declarative_base
from sqlalchemy import create_engine, Column, Integer, String, Float, JSON, ForeignKey, text
from sqlalchemy.orm import declarative_base


DB_URL = os.getenv("DB_URL") or "mysql+pymysql://root:naveen123@localhost:3306/shopify_insights"
print(">>> DB_URL is:", DB_URL)

engine = create_engine(DB_URL, echo=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
PERSISTENCE_ENABLED = True


print(">>> PERSISTENCE_ENABLED:", PERSISTENCE_ENABLED)
print(">>> SessionLocal is:", SessionLocal)

app = FastAPI(title="Shopify Insights Fetcher", version="1.0.0")

from sqlalchemy import text

@app.get("/test-db")
def test_db():
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))  # wrap SQL in text()
        return {"status": "Database connected successfully!"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        db.close()

# --- Test endpoint ---

try:
    if DB_URL:
        from sqlalchemy import create_engine, Column, Integer, String, Text, JSON as SA_JSON, UniqueConstraint
        from sqlalchemy.orm import declarative_base, sessionmaker
        engine = create_engine(DB_URL, pool_pre_ping=True, future=True)
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        Base = declarative_base()

        class BrandModel(Base):
            __tablename__ = "brands"
            id = Column(Integer, primary_key=True)
            domain = Column(String(255), unique=True, nullable=False)
            name = Column(String(255))
            logo_url = Column(Text)
            context = Column(Text)  # store full JSON as text

        class ProductModel(Base):
            __tablename__ = "products"
            id = Column(Integer, primary_key=True)
            brand_domain = Column(String(255), nullable=False)
            handle = Column(String(255), nullable=False)
            title = Column(String(512))
            url = Column(Text)
            price = Column(String(64))
            image = Column(Text)
            __table_args__ = (UniqueConstraint("brand_domain", "handle", name="uq_brand_handle"),)

        Base.metadata.create_all(engine)
    else:
        engine = None
        SessionLocal = None
        Base = None
except Exception as e:
    # Don't crash app if DB not reachable; continue without persistence
    engine = None
    SessionLocal = None
    Base = None

# ---------- Pydantic Models ----------
from sqlalchemy.orm import declarative_base
Base = declarative_base()

class BrandModel(Base):
    __tablename__ = "BrandModel"
    id = Column(Integer, primary_key=True, index=True)
    domain = Column(String(255), unique=True, index=True)
    name = Column(String(255))
    logo_url = Column(String(255))
    context = Column(JSON)

class Product(BaseModel):
    title: str
    handle: str
    url: Optional[HttpUrl] = None
    price: Optional[str] = None
    image: Optional[HttpUrl] = None
    available: Optional[bool] = None

class Policy(BaseModel):
    url: Optional[HttpUrl] = None
    text_snippet: Optional[str] = None

class FAQItem(BaseModel):
    question: str
    answer: Optional[str] = None
    url: Optional[HttpUrl] = None

class ImportantLinks(BaseModel):
    order_tracking: Optional[HttpUrl] = None
    contact_us: Optional[HttpUrl] = None
    blog: Optional[HttpUrl] = None
    terms: Optional[HttpUrl] = None
    shipping: Optional[HttpUrl] = None

class SocialHandles(BaseModel):
    instagram: Optional[HttpUrl] = None
    facebook: Optional[HttpUrl] = None
    tiktok: Optional[HttpUrl] = None
    youtube: Optional[HttpUrl] = None
    twitter: Optional[HttpUrl] = Field(default=None, description="X/Twitter")
    linkedin: Optional[HttpUrl] = None
    pinterest: Optional[HttpUrl] = None

class ContactDetails(BaseModel):
    emails: List[str] = []
    phones: List[str] = []

class BrandContext(BaseModel):
    domain: str
    name: Optional[str] = None
    logo_url: Optional[HttpUrl] = None
    about: Optional[str] = None

    whole_product_catalog_count: int
    whole_product_catalog: List[Product] = []

    hero_products: List[Product] = []

    privacy_policy: Optional[Policy] = None
    return_policy: Optional[Policy] = None
    refund_policy: Optional[Policy] = None

    faqs: List[FAQItem] = []

    social_handles: SocialHandles
    contact_details: ContactDetails
    important_links: ImportantLinks

# ---------- Utilities ----------
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
)

HEADERS = {"User-Agent": USER_AGENT, "Accept": "text/html,application/json"}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:(?:\+\d{1,3})?[-.\s]?)?(?:\(\d{2,4}\)|\d{2,4})[-.\s]?\d{3,4}[-.\s]?\d{3,4}")

SOCIAL_PATTERNS = {
    "instagram": re.compile(r"https?://(?:www\.)?instagram\.com/[A-Za-z0-9_.-]+/?"),
    "facebook": re.compile(r"https?://(?:www\.)?facebook\.com/[A-Za-z0-9_.-]+/?"),
    "tiktok": re.compile(r"https?://(?:www\.)?tiktok\.com/@[A-Za-z0-9_.-]+/?"),
    "youtube": re.compile(r"https?://(?:www\.)?(?:youtube\.com/(?:c/|@|channel/)[A-Za-z0-9_.-]+|youtu\.be/[A-Za-z0-9_.-]+)"),
    "twitter": re.compile(r"https?://(?:www\.)?(?:twitter\.com|x\.com)/[A-Za-z0-9_.-]+/?"),
    "linkedin": re.compile(r"https?://(?:www\.)?linkedin\.com/company/[A-Za-z0-9_.-]+/?"),
    "pinterest": re.compile(r"https?://(?:www\.)?pinterest\.\w+/[A-Za-z0-9_/.-]+"),
}

IMPORTANT_LINK_HINTS = {
    "order_tracking": ["track", "tracking", "order-tracking", "track-order", "order status"],
    "contact_us": ["contact", "support"],
    "blog": ["blog", "stories", "journal"],
    "terms": ["terms", "terms-of-service", "terms and conditions"],
    "shipping": ["shipping", "delivery"],
}

POLICY_HINTS = {
    "privacy": ["privacy"],
    "refund": ["refund"],
    "return": ["return"],
}

FAQ_HINTS = ["faq", "faqs", "help-center", "help"]

@dataclass
class NormalizedURL:
    scheme: str
    netloc: str
    base: str


def normalize_url(url: str) -> NormalizedURL:
    if not re.match(r"^https?://", url):
        url = "https://" + url.strip()
    parts = tldextract.extract(url)
    netloc = ".".join(filter(None, [parts.subdomain, parts.domain, parts.suffix]))
    base = f"https://{netloc}"
    return NormalizedURL("https", netloc, base)


async def fetch_text(client: httpx.AsyncClient, url: str) -> Tuple[int, str, Optional[str]]:
    try:
        r = await client.get(url, timeout=15.0)
        ct = r.headers.get("content-type", "")
        return r.status_code, r.text, ct
    except httpx.HTTPError:
        return 0, "", None


def soup_text(soup: BeautifulSoup, max_len: int = 1000) -> str:
    text = re.sub(r"\s+", " ", soup.get_text(separator=" ").strip())
    return text[:max_len]


def absolute_url(base: str, href: str) -> Optional[str]:
    if not href:
        return None
    if href.startswith("http://") or href.startswith("https://"):
        return href
    if href.startswith("//"):
        return f"https:{href}"
    if href.startswith("/"):
        return base + href
    if href.startswith("#"):
        return None
    return base + "/" + href


async def discover_policy(client: httpx.AsyncClient, base: str, hints: List[str]) -> Optional[Policy]:
    # Try common /policies paths first
    for hint in hints:
        urls = [
            f"{base}/policies/{hint}-policy",
            f"{base}/pages/{hint}",
            f"{base}/{hint}-policy",
        ]
        for u in urls:
            status, html, ct = await fetch_text(client, u)
            if status == 200 and html:
                s = BeautifulSoup(html, "lxml")
                return Policy(url=u, text_snippet=soup_text(s))
    return None


async def discover_faqs(client: httpx.AsyncClient, base: str, homepage_html: str) -> List[FAQItem]:
    faqs: List[FAQItem] = []
    soup = BeautifulSoup(homepage_html, "lxml")
    candidates = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].lower()
        if any(h in href for h in FAQ_HINTS):
            absu = absolute_url(base, a["href"])
            if absu:
                candidates.add(absu)

    # Visit each candidate and try to parse Q/A patterns
    for url in list(candidates)[:5]:  # cap to 5 pages
        status, html, ct = await fetch_text(client, url)
        if status != 200 or not html:
            continue
        s = BeautifulSoup(html, "lxml")
        # Very simple Q/A extraction: look for question-like headings and following paragraphs
        for qtag in s.find_all(["h2", "h3", "summary", "dt"]):
            qtext = qtag.get_text(strip=True)
            if len(qtext) < 3:
                continue
            # Find answer sibling
            ans = None
            nxt = qtag.find_next_sibling(["p", "div", "dd"])
            if nxt:
                ans = re.sub(r"\s+", " ", nxt.get_text(" ", strip=True))
            if qtext and ("?" in qtext or len(qtext.split()) <= 12):
                faqs.append(FAQItem(question=qtext, answer=ans, url=url))
        # Also look for <details>
        for det in s.find_all("details"):
            summary = det.find("summary")
            if summary:
                q = summary.get_text(strip=True)
                a = re.sub(r"\s+", " ", det.get_text(" ", strip=True))
                faqs.append(FAQItem(question=q, answer=a, url=url))
    # Deduplicate by question
    seen = set()
    uniq: List[FAQItem] = []
    for item in faqs:
        key = slugify(item.question)[:120]
        if key not in seen:
            seen.add(key)
            uniq.append(item)
    return uniq


def parse_socials(html: str) -> SocialHandles:
    result: Dict[str, Optional[str]] = {k: None for k in SOCIAL_PATTERNS.keys()}
    for name, pat in SOCIAL_PATTERNS.items():
        m = pat.search(html)
        if m:
            result[name] = m.group(0)
    return SocialHandles(**result)


def parse_contacts(soup: BeautifulSoup) -> ContactDetails:
    text = soup_text(soup, max_len=10_000)
    emails = sorted(set(EMAIL_RE.findall(text)))
    phones = set(PHONE_RE.findall(text))
    # tel: links
    for a in soup.find_all("a", href=True):
        href = a["href"].lower()
        if href.startswith("tel:"):
            phones.add(href.split(":", 1)[1])
        if href.startswith("mailto:"):
            emails.append(href.split(":", 1)[1])
    emails = sorted(set(emails))
    return ContactDetails(emails=emails, phones=sorted(phones))


def extract_important_links(base: str, soup: BeautifulSoup) -> ImportantLinks:
    links: Dict[str, Optional[str]] = {k: None for k in IMPORTANT_LINK_HINTS.keys()}
    for a in soup.find_all("a", href=True):
        label = (a.get_text(" ", strip=True) or "").lower()
        href = a["href"].lower()
        absu = absolute_url(base, a["href"])
        for key, hints in IMPORTANT_LINK_HINTS.items():
            if any(h in href or h in label for h in hints):
                if not links[key]:
                    links[key] = absu
    return ImportantLinks(**links)


async def fetch_products_via_products_json(client: httpx.AsyncClient, base: str) -> List[Product]:
    products: List[Product] = []
    # Try /products.json?limit=250
    url = f"{base}/products.json?limit=250"
    status, body, ct = await fetch_text(client, url)
    if status == 200 and body and "products" in body:
        try:
            data = json.loads(body)
            for p in data.get("products", []):
                handle = p.get("handle") or slugify(p.get("title", ""))
                prod_url = f"{base}/products/{handle}" if handle else None
                image = None
                if p.get("image"):
                    image = p["image"].get("src")
                price = None
                if p.get("variants"):
                    price = p["variants"][0].get("price")
                products.append(
                    Product(
                        title=p.get("title", ""),
                        handle=handle or "",
                        url=prod_url,
                        price=str(price) if price is not None else None,
                        image=image,
                        available=p.get("status") == "active",
                    )
                )
        except Exception:
            pass
    # Fallback to /collections/all/products.json?page=N
    if not products:
        for page in range(1, 6):  # cap 5 pages
            url = f"{base}/collections/all/products.json?page={page}&limit=250"
            status, body, ct = await fetch_text(client, url)
            if status != 200 or not body or "products" not in body:
                break
            try:
                data = json.loads(body)
                if not data.get("products"):
                    break
                for p in data.get("products", []):
                    handle = p.get("handle") or slugify(p.get("title", ""))
                    prod_url = f"{base}/products/{handle}" if handle else None
                    image = None
                    if p.get("image"):
                        image = p["image"].get("src")
                    price = None
                    if p.get("variants"):
                        price = p["variants"][0].get("price")
                    products.append(
                        Product(
                            title=p.get("title", ""),
                            handle=handle or "",
                            url=prod_url,
                            price=str(price) if price is not None else None,
                            image=image,
                            available=p.get("status") == "active",
                        )
                    )
            except Exception:
                break
    # Deduplicate by handle
    seen = set()
    deduped: List[Product] = []
    for p in products:
        if p.handle and p.handle not in seen:
            seen.add(p.handle)
            deduped.append(p)
    return deduped


async def discover_hero_products(client: httpx.AsyncClient, base: str, homepage_html: str) -> List[Product]:
    soup = BeautifulSoup(homepage_html, "lxml")
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/products/" in href:
            absu = absolute_url(base, href)
            if absu:
                links.append(absu)
    # Keep first 12 distinct product links (hero likely appear early)
    seen = set()
    prod_links = []
    for u in links:
        if u not in seen:
            seen.add(u)
            prod_links.append(u)
        if len(prod_links) >= 12:
            break

    results: List[Product] = []
    # Try to fetch each product page for title & image
    tasks = [fetch_text(client, u + ".json") for u in prod_links]
    json_responses = await asyncio.gather(*tasks, return_exceptions=True)
    for (u, jr) in zip(prod_links, json_responses):
        try:
            if isinstance(jr, Exception):
                raise jr
            status, body, _ = jr
            if status == 200 and body and "product" in body:
                data = json.loads(body)
                p = data.get("product", {})
                handle = p.get("handle") or slugify(p.get("title", ""))
                image = None
                if p.get("image"):
                    image = p["image"].get("src")
                price = None
                if p.get("variants"):
                    price = p["variants"][0].get("price")
                results.append(
                    Product(
                        title=p.get("title", ""),
                        handle=handle or "",
                        url=u,
                        price=str(price) if price is not None else None,
                        image=image,
                        available=p.get("status") == "active",
                    )
                )
        except Exception:
            # Fallback: parse HTML title only
            status2, html2, _ = await fetch_text(client, u)
            if status2 == 200 and html2:
                s = BeautifulSoup(html2, "lxml")
                title = s.find("h1")
                results.append(
                    Product(title=title.get_text(strip=True) if title else u.split("/")[-1], handle=slugify(u), url=u)
                )
    # Dedup by handle
    seen = set()
    uniq: List[Product] = []
    for p in results:
        if p.handle not in seen:
            seen.add(p.handle)
            uniq.append(p)
    return uniq


async def infer_brand_name_logo_about(soup: BeautifulSoup) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    # Try og:site_name or title for name
    name = None
    logo = None
    about = None
    og_site = soup.find("meta", property="og:site_name")
    if og_site and og_site.get("content"):
        name = og_site["content"].strip()
    if not name and soup.title and soup.title.string:
        name = soup.title.string.strip().split("–")[0].strip()

    # Try logo via meta or img[alt*=logo]
    og_image = soup.find("meta", property="og:image")
    if og_image and og_image.get("content"):
        logo = og_image["content"].strip()
    if not logo:
        img = soup.find("img", attrs={"alt": re.compile("logo", re.I)})
        if img and img.get("src"):
            logo = img["src"]

    # About: look for /pages/about link and fetch
    about = None
    return name, logo, about


async def discover_about(client: httpx.AsyncClient, base: str, homepage_soup: BeautifulSoup) -> Optional[str]:
    for a in homepage_soup.find_all("a", href=True):
        href = a["href"].lower()
        label = (a.get_text(" ", strip=True) or "").lower()
        if "/about" in href or "about" in label:
            absu = absolute_url(base, a["href"])
            if absu:
                status, html, _ = await fetch_text(client, absu)
                if status == 200 and html:
                    s = BeautifulSoup(html, "lxml")
                    return soup_text(s, 1500)
    return None


async def extract_brand_context(website_url: str) -> BrandContext:
    norm = normalize_url(website_url)

    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True) as client:
        # 1) Fetch homepage
        status, html, ct = await fetch_text(client, norm.base)
        if status == 404:
            raise HTTPException(status_code=401, detail="Website not found")
        if status == 0 or status >= 500 or not html:
            raise HTTPException(status_code=500, detail="Failed to fetch homepage")

        home_soup = BeautifulSoup(html, "lxml")

        # 2) Infer brand name/logo and About page
        name, logo, _ = await infer_brand_name_logo_about(home_soup)
        about = await discover_about(client, norm.base, home_soup)

        # 3) Socials, contacts, important links
        socials = parse_socials(html)
        contacts = parse_contacts(home_soup)
        links = extract_important_links(norm.base, home_soup)

        # 4) Policies
        privacy = await discover_policy(client, norm.base, POLICY_HINTS["privacy"])
        refund = await discover_policy(client, norm.base, POLICY_HINTS["refund"])
        ret = await discover_policy(client, norm.base, POLICY_HINTS["return"])

        # 5) Whole product catalog
        products = await fetch_products_via_products_json(client, norm.base)

        # 6) Hero products (from homepage)
        hero = await discover_hero_products(client, norm.base, html)

    ctx = BrandContext(
        domain=norm.netloc,
        name=name,
        logo_url=logo,
        about=about,
        whole_product_catalog_count=len(products),
        whole_product_catalog=products,
        hero_products=hero,
        privacy_policy=privacy,
        refund_policy=refund,
        return_policy=ret,
        faqs=[],  # Filled below after homepage content reuse
        social_handles=socials,
        contact_details=contacts,
        important_links=links,
    )

    # FAQs can be many and involve more requests; do it after base fields
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True) as client:
        status2, html2, _ = await fetch_text(client, norm.base)
        if status2 == 200 and html2:
            faq_items = await discover_faqs(client, norm.base, html2)
            ctx.faqs = faq_items

    return ctx


# ---------- FastAPI App ----------


class ExtractRequest(BaseModel):
    website_url: str
    persist: Optional[bool] = False



@app.get("/health")
async def health():
    return {"status": "ok"}

@app.post("/extract", response_model=BrandContext)
async def extract(req: ExtractRequest):
    try:
        ctx = await extract_brand_context(req.website_url)
        # Optional persistence (BONUS)
        if req.persist and SessionLocal and engine:
            session = SessionLocal()
            try:
                # Upsert brand
                bm = session.query(BrandModel).filter(BrandModel.domain == ctx.domain).one_or_none()
                if not bm:
                    bm = BrandModel(domain=ctx.domain)
                bm.name = ctx.name
                bm.logo_url = ctx.logo_url
                bm.context = ctx.model_dump_json()
                session.merge(bm)
                session.commit()
                # Upsert products (lightweight)
                for p in ctx.whole_product_catalog[:1000]:  # cap to 1000
                    pm = (
                        session.query(ProductModel)
                        .filter(ProductModel.brand_domain == ctx.domain, ProductModel.handle == p.handle)
                        .one_or_none()
                    )
                    if not pm:
                        pm = ProductModel(brand_domain=ctx.domain, handle=p.handle)
                    pm.title = p.title
                    pm.url = str(p.url) if p.url else None
                    pm.price = p.price
                    pm.image = str(p.image) if p.image else None
                    session.merge(pm)
                session.commit()
            finally:
                session.close()
        return ctx
    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# Simple retrieval by domain if persisted
@app.get("/brand")
async def get_brand(domain: str = Query(..., description="Brand domain, e.g., memy.co.in")):
    if not PERSISTENCE_ENABLED:
        raise HTTPException(status_code=400, detail="Persistence not enabled. Set DB_URL")

    session = SessionLocal()
    try:
       try:
            bm = session.query(BrandModel).filter(BrandModel.domain == domain).one_or_none()
       except Exception as e:
            print("DB query error:", e)
            raise
       if not bm:
            raise HTTPException(status_code=404, detail="Brand not found")
       return JSONResponse(content=json.loads(bm.context))
    finally:
        session.close()



# ---------- BONUS: naive competitor discovery (optional endpoint) ----------
# Heuristic-only: find brands linked from the footer/blog as "Our partners" or "As seen in",
# and search DuckDuckGo lite without API (best-effort, may be blocked by some environments).
class CompetitorsResponse(BaseModel):
    brand: str
    competitors: List[str]

@app.get("/competitors", response_model=CompetitorsResponse)
async def competitors(website_url: str):
    norm = normalize_url(website_url)
    comp: List[str] = []
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True) as client:
        status, html, _ = await fetch_text(client, norm.base)
        if status != 200 or not html:
            raise HTTPException(status_code=401, detail="Website not found")
        s = BeautifulSoup(html, "lxml")
        # Collect external brand-like links
        for a in s.find_all("a", href=True):
            href = a["href"]
            if href.startswith("http") and norm.netloc not in href:
                # keep only shopify-looking or store-looking domains
                if any(k in href for k in ["myshopify.com", "/products/", "/collections/"]):
                    comp.append(href)
    # Dedup and cap
    seen = set()
    uniq = []
    for u in comp:
        domain = tldextract.extract(u)
        net = ".".join(filter(None, [domain.subdomain, domain.domain, domain.suffix]))
        if net and net not in seen:
            seen.add(net)
            uniq.append(f"https://{net}")
        if len(uniq) >= 5:
            break
    return CompetitorsResponse(brand=norm.base, competitors=uniq)
