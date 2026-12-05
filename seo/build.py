"""Build the Truederm site for GitHub Pages.

Turns the single-page site (index.html, with #/ links) into real pages:
  - every page gets its own address, e.g. /treatments/acne-treatment/
  - each page is pre-rendered (content is in the HTML, not only added by JavaScript)
  - each page gets its own <title>, meta description, canonical and social tags
  - sitemap.xml lists every page
Old #/ links keep working: they are rewritten to the new address in the browser.

Usage: python3 seo/build.py index.html seo/head.html _site
Needs: pip install playwright && python3 -m playwright install chromium
"""
import hashlib
import html
import json
import re
import shutil
import sys
import threading
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITE = "https://truederm.in"
BRAND = "Truederm by Dr. Rajat"

# Descriptions for the fixed pages (treatment and blog pages use their own summaries).
PAGE_DESC = {
    "": "Dermatologist and skin specialist in Lajpat Nagar, Delhi. Dr. Rajat, ex-faculty AIIMS New Delhi, MD (PGIMER): acne scars, hair transplant, lasers and skin surgery.",
    "about-dr-rajat": "Dr. Rajat Choudhary is a dermatologist and dermatosurgeon former faculty at AIIMS New Delhi, trained at PGIMER Chandigarh, practising at Truederm in Lajpat Nagar II, New Delhi.",
    "about-clinic": "Truederm by Dr. Rajat is a doctor-led skin, hair and aesthetics clinic in Lajpat Nagar II, New Delhi. See the clinic, timings and how a visit works.",
    "conditions": "Skin, hair and nail conditions treated by Dr. Rajat in Lajpat Nagar, Delhi: acne, acne scars, pigmentation, hair fall, vitiligo, xanthelasma, lipoma, cysts, hidradenitis and skin cancer.",
    "treatments": "Treatments by Dr. Rajat in Lajpat Nagar, Delhi: acne scars, nanofat, FUE hair transplant, electrolysis, xanthelasma, lipoma, cyst and skin cancer surgery, lasers and more.",
    "before-after": "Before and after results of acne, acne scar, scar revision, xanthelasma excision and aesthetic treatments by Dr. Rajat at Truederm, Lajpat Nagar, New Delhi.",
    "reviews": "Patient reviews of Dr. Rajat and Truederm, Lajpat Nagar, New Delhi, from Google and Practo.",
    "blog": "Dr. Rajat explains: clear, evidence-based articles on acne scars, hair fall, pigmentation, fillers, sunscreen and vitiligo.",
    "faqs": "Answers to common questions about appointments, fees, treatments and visiting Truederm by Dr. Rajat in Lajpat Nagar, New Delhi.",
    "contact": "Book an appointment with Dr. Rajat at Truederm, A-10 Lajpat Nagar II, New Delhi. Call or WhatsApp +91 93116 46433. Open Mon, Wed to Sun, 10 am to 7 pm.",
}

# Addresses from the old website, sent to the closest new page.
OLD_REDIRECTS = {
    "about": "/about-dr-rajat/", "about-us": "/about-dr-rajat/",
    "services": "/treatments/", "service": "/treatments/",
    "blogs": "/blog/", "contact-us": "/contact/", "contact": "/contact/",
}


def patch_js_and_links(src: str) -> str:
    """Switch the site from #/page links to real /page/ addresses."""
    s = src
    n_before = s.count("#/")

    # Highlight of the current menu item.
    old = 'l.getAttribute("href")===`#/${a||""}`'
    assert old in s, "nav highlight code not found"
    s = s.replace(old, 'l.getAttribute("href")===(a?`/${a}/`:"/")')

    # Every remaining #/ link -> /path/ (keeping any ?query).
    def repl(m):
        path, query = m.group(1), m.group(2) or ""
        return "/" + (path + "/" if path else "") + query
    s = re.sub(r'#/((?:[A-Za-z0-9_.\-/]|\$\{[^}]*\})*)(\?[^"\'`\s<]*)?', repl, s)
    assert "#/" not in s, "some #/ links were not converted"
    # Router reads the address bar path instead of the #.
    old = 'const raw = location.hash.replace(/^#\\/?/,"");'
    assert old in s, "router code not found"
    s = s.replace(old, 'const raw = location.hash.startsWith("#/") ? location.hash.slice(2).replace(/\\/+(?=\\?|$)/,"") : location.pathname.replace(/^\\/+|\\/+$/g,"") + location.search;')

    # Treatment page titles name the area, e.g. "Acne Treatment in Lajpat Nagar, Delhi".
    old = 'document.title = `${title || "Truederm"} | Truederm by Dr. Rajat`;'
    assert old in s, "title code not found"
    s = s.replace(old, 'document.title = `${title || "Truederm"}${a==="treatments"&&b&&title?" in Lajpat Nagar, Delhi":""} | Truederm by Dr. Rajat`;')

    # Navigation: old #/ links are converted, clicks on /links don't reload the page.
    old = 'window.addEventListener("hashchange", route);'
    assert old in s, "hashchange listener not found"
    s = s.replace(old, (
        'if(location.hash.startsWith("#/")){ const p=location.hash.slice(2).split("?"); const c=p[0].replace(/\\/+$/,""); '
        'history.replaceState(null,"","/"+(c?c+"/":"")+(p[1]?"?"+p[1]:"")); }\n'
        '  window.addEventListener("popstate", route);\n'
        '  document.addEventListener("click", e => { const a=e.target.closest("a"); '
        'if(!a||e.defaultPrevented||e.button!==0||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||a.target==="_blank") return; '
        'const h=a.getAttribute("href"); if(!h||!h.startsWith("/")||h.startsWith("//")) return; '
        'e.preventDefault(); if(h!==location.pathname+location.search) history.pushState(null,"",h); route(); });'
    ))

    print(f"converted {n_before} #/ links")
    return s


def externalize_images(s: str, dirs) -> str:
    """Move embedded base64 images into cached files under /media/img/ so pages stay light."""
    ext = {"webp": "webp", "png": "png", "jpeg": "jpg", "jpg": "jpg", "svg+xml": "svg"}
    def repl(m):
        kind, data = m.group(1), m.group(2)
        raw = __import__("base64").b64decode(data)
        name = hashlib.sha1(raw).hexdigest()[:14] + "." + ext[kind]
        for d in dirs:
            p = Path(d) / "media" / "img"
            p.mkdir(parents=True, exist_ok=True)
            if not (p / name).exists():
                (p / name).write_bytes(raw)
        return "/media/img/" + name
    before = len(s)
    s = re.sub(r"data:image/(webp|png|jpeg|jpg|svg\+xml);base64,([A-Za-z0-9+/=]+)", repl, s)
    print(f"page size {before // 1024} KB -> {len(s) // 1024} KB")
    # Load the hero photo first (largest image on the home page).
    m = re.search(r"\.im-hero\{background-image:url\((/media/img/[^)]+)\)", s)
    if m:
        s = s.replace("</head>", f'<link rel="preload" as="image" href="{m.group(1)}" fetchpriority="high">\n</head>', 1)
    return s


def add_global_head(s: str, head_extra: str) -> str:
    assert "</head>" in s
    return s.replace("</head>", head_extra + "\n</head>", 1)


def page_head(path: str, title: str, desc: str, extra_ld=None) -> str:
    url = f"{SITE}/{path + '/' if path else ''}"
    t, d = html.escape(title, quote=True), html.escape(desc, quote=True)
    out = [
        f'<link rel="canonical" href="{url}">',
        f'<meta property="og:url" content="{url}">',
        f'<meta property="og:title" content="{t}">',
        f'<meta property="og:description" content="{d}">',
        f'<meta name="twitter:title" content="{t}">',
        f'<meta name="twitter:description" content="{d}">',
        f'<meta property="og:image" content="{SITE}/og-image.jpg">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        f'<meta name="twitter:image" content="{SITE}/og-image.jpg">',
    ]
    for ld in extra_ld or []:
        out.append('<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False).replace("</", "<\\/") + "</script>")
    return "\n".join(out)


def clip(text: str, n=158) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def prerender(template_dir: Path):
    """Open every page in headless Chrome and collect its content and details."""
    from playwright.sync_api import sync_playwright

    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(template_dir)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/"
    pages = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page()
        # Keep pre-rendering offline: block maps, fonts and other outside requests.
        pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) or r.request.url.startswith("data:") else r.abort())
        pg.goto(base, wait_until="load")
        routes = pg.evaluate("""() => [""].concat(
            Object.keys(TITLES).filter(k => k),
            T.map(t => "treatments/" + t.slug),
            POSTS.map(p => "blog/" + p.slug))""")
        for r in routes:
            pg.evaluate("r => { history.pushState(null, '', '/' + (r ? r + '/' : '')); route(); }", r)
            info = pg.evaluate("""() => {
                const app = document.querySelector('#app').cloneNode(true);
                app.querySelectorAll('iframe, .mapbox .mapopen').forEach(e => e.remove());
                const [a, b] = location.pathname.replace(/^\\/+|\\/+$/g, '').split('/');
                let desc = null, ld = null;
                if (a === 'treatments' && b) { const t = bySlug[b]; desc = t.short; ld = {name: t.name, group: (GROUPS.find(g => g.id === t.group) || {}).name}; }
                if (a === 'blog' && b) { const p = POSTS.find(p => p.slug === b); desc = p.excerpt; ld = {title: p.title}; }
                return {title: document.title, app: app.innerHTML, desc, ld,
                        notfound: !!document.querySelector('#app') && /Page not found/.test(document.title)};
            }""")
            assert not info["notfound"], f"route {r} rendered as not found"
            info["path"] = r
            pages.append(info)
        faqs = pg.evaluate("() => FAQS")
        logo_src = pg.evaluate("() => document.querySelector('.logo img').src")
        treat = pg.evaluate("() => T.map(t => ({slug: t.slug, name: t.name, faqs: t.faqs, group: (GROUPS.find(g => g.id === t.group) || {}).name}))")
        # Social share image (1200x630) made from the clinic photo already in the page.
        pg.set_viewport_size({"width": 1200, "height": 630})
        pg.evaluate("""() => { document.body.innerHTML = '<div class="im-consult" style="position:fixed;inset:0;background-size:cover;background-position:center 30%"></div>'
          + '<div style="position:fixed;left:0;right:0;bottom:0;padding:28px 44px;background:linear-gradient(0deg,rgba(14,58,63,.92),rgba(14,58,63,0));color:#fff;font:600 38px/1.2 Georgia,serif">'
          + 'Truederm by Dr. Rajat<div style="font:400 24px/1.4 Arial,sans-serif;margin-top:6px">Dermatologist &amp; dermatosurgeon · Ex-Faculty, AIIMS New Delhi · Lajpat Nagar, Delhi</div></div>';
          window.scrollTo(0,0); }""")
        pg.wait_for_timeout(300)
        og_jpg = pg.screenshot(type="jpeg", quality=85)
        # Favicons: the "t" of the Truederm logo with a dot, so Google shows the brand instead of a globe.
        icons = {}
        for name, size, radius in (("favicon-48.png", 48, 11), ("favicon.png", 192, 44), ("apple-touch-icon.png", 180, 0)):
            pg.set_viewport_size({"width": size, "height": size})
            pg.evaluate("""([logo, n, r]) => { const k = n / 192;
              document.body.style.cssText = 'margin:0;background:transparent';
              document.body.innerHTML = `<div id="ic" style="width:${n}px;height:${n}px;border-radius:${r}px;background:#fff;position:relative;overflow:hidden">`
                + `<div style="position:absolute;inset:0;background:url(${logo}) no-repeat;background-size:${1120*k}px ${310*k}px;background-position:${52*k}px ${-28*k}px"></div>`
                + `<div style="position:absolute;left:${123*k}px;top:0;right:0;bottom:0;background:#fff"></div>`
                + `<div style="position:absolute;width:${26*k}px;height:${26*k}px;border-radius:50%;background:#FFC928;left:${130*k}px;top:${136*k}px"></div></div>`; }""",
                [logo_src, size, radius])
            pg.wait_for_timeout(150)
            icons[name] = pg.locator("#ic").screenshot(type="png", omit_background=True)
        browser.close()
    srv.shutdown()
    return pages, faqs, treat, og_jpg, icons


def main():
    src, head_file, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    s = patch_js_and_links(src.read_text(encoding="utf-8"))
    s = add_global_head(s, head_file.read_text(encoding="utf-8"))

    # Template (no per-page tags yet) used for pre-rendering.
    tmp = out / "_template"
    tmp.mkdir(exist_ok=True)
    s = externalize_images(s, [tmp, out])
    media_src = src.parent / "media"
    if media_src.is_dir():
        shutil.copytree(media_src, tmp / "media", dirs_exist_ok=True)
    (tmp / "index.html").write_text(s, encoding="utf-8")
    pages, faqs, treat, og_jpg, icons = prerender(tmp)
    (out / "og-image.jpg").write_bytes(og_jpg)
    for name, data in icons.items():
        (out / name).write_bytes(data)
    tmap = {t["slug"]: t for t in treat}
    shutil.rmtree(tmp)

    app_open = '<main id="app">'
    i = s.index(app_open) + len(app_open)
    j = s.index("</main>", i)
    title_re = re.compile(r"<title>.*?</title>", re.S)
    desc_re = re.compile(r'<meta name="description" content="[^"]*">')
    assert title_re.search(s) and desc_re.search(s)

    for p in pages:
        path = p["path"]
        desc = clip(p["desc"] + " Truederm by Dr. Rajat, Lajpat Nagar, New Delhi.") if p["desc"] else PAGE_DESC.get(path, PAGE_DESC[""])
        title = p["title"] if path else "Dermatologist & Skin Specialist in Lajpat Nagar, Delhi | Truederm by Dr. Rajat"
        url = f"{SITE}/{path + '/' if path else ''}"
        ld = []
        if path:
            crumbs = [("Home", f"{SITE}/")]
            parts = path.split("/")
            if len(parts) == 2:
                parent = {"treatments": "Treatments", "blog": "Dr. Rajat explains"}[parts[0]]
                crumbs.append((parent, f"{SITE}/{parts[0]}/"))
            crumbs.append((title.split(" | ")[0], url))
            ld.append({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": n + 1, "name": nm, "item": u} for n, (nm, u) in enumerate(crumbs)]})
        if path.startswith("treatments/"):
            ld.append({"@context": "https://schema.org", "@type": "MedicalWebPage", "name": title.split(" | ")[0], "url": url,
                       "description": desc, "about": {"@type": "MedicalProcedure", "name": p["ld"]["name"]},
                       "reviewedBy": {"@type": "Physician", "name": "Dr. Rajat Choudhary"},
                       "provider": {"@id": f"{SITE}/#clinic"}})
        if path.startswith("treatments/"):
            t = tmap.get(path.split("/")[1])
            if t and t["faqs"]:
                ld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                    {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in t["faqs"]]})
        if path == "treatments":
            ld.append({"@context": "https://schema.org", "@type": "ItemList", "name": "Treatments at Truederm by Dr. Rajat",
                       "itemListElement": [{"@type": "ListItem", "position": n + 1, "name": t["name"],
                                            "url": f"{SITE}/treatments/{t['slug']}/"} for n, t in enumerate(treat)]})
        if not path:
            ld.append({"@context": "https://schema.org", "@type": "MedicalClinic", "@id": f"{SITE}/#clinic",
                       "availableService": [{"@type": "MedicalProcedure", "name": t["name"],
                                             "url": f"{SITE}/treatments/{t['slug']}/"} for t in treat]})
        vids = {"": [("anniversary", "Truederm by Dr. Rajat turns one", "Highlights from the first anniversary celebration at Truederm by Dr. Rajat, Lajpat Nagar II, New Delhi.")],
                "about-clinic": [("clinic-tour", "Tour of Truederm by Dr. Rajat, Lajpat Nagar", "A short walk through Truederm by Dr. Rajat: entrance, waiting lounge, reception and procedure rooms at A-10, Lajpat Nagar II, New Delhi.")],
                "about-dr-rajat": [("credentials", "Dr. Rajat Choudhary's certificates and awards", "Certificates and awards of dermatologist Dr. Rajat Choudhary at Truederm, Lajpat Nagar, New Delhi.")]}
        for slug, vname, vdesc in vids.get(path, []):
            ld.append({"@context": "https://schema.org", "@type": "VideoObject", "name": vname, "description": vdesc,
                       "thumbnailUrl": f"{SITE}/media/{slug}.jpg", "contentUrl": f"{SITE}/media/{slug}.mp4",
                       "uploadDate": "2026-12-05", "publisher": {"@id": f"{SITE}/#clinic"}})
        if path.startswith("blog/"):
            ld.append({"@context": "https://schema.org", "@type": "BlogPosting", "headline": p["ld"]["title"], "url": url,
                       "description": desc, "author": {"@type": "Physician", "name": "Dr. Rajat Choudhary"},
                       "publisher": {"@id": f"{SITE}/#clinic"}, "mainEntityOfPage": url})
        if path == "faqs":
            ld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faqs]})

        doc = s[:i] + p["app"] + s[j:]
        doc = title_re.sub(lambda m: f"<title>{html.escape(title)}</title>", doc, count=1)
        doc = desc_re.sub(lambda m: f'<meta name="description" content="{html.escape(desc, quote=True)}">', doc, count=1)
        doc = doc.replace("</head>", page_head(path, title, desc, ld) + "\n</head>", 1)
        dest = out / path / "index.html" if path else out / "index.html"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(doc, encoding="utf-8")
        print(f"page /{path + '/' if path else ''}  ->  {title}")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    def img_tags(path):
        if path == "":
            names = [f"anniversary/{n}" for n in sorted(p.stem for p in (src.parent / "media" / "anniversary").glob("*.webp"))] if (src.parent / "media" / "anniversary").is_dir() else []
            return "".join(f"<image:image><image:loc>{SITE}/media/{n}.webp</image:loc></image:image>" for n in names)
        return ""
    urls = "\n".join(
        f"  <url><loc>{SITE}/{p['path'] + '/' if p['path'] else ''}</loc><lastmod>{today}</lastmod>"
        f"<priority>{'1.0' if not p['path'] else '0.8' if p['path'].startswith(('treatments', 'contact')) else '0.6'}</priority>{img_tags(p['path'])}</url>"
        for p in pages)
    (out / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n{urls}\n</urlset>\n',
        encoding="utf-8")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n", encoding="utf-8")
    redirects = json.dumps(OLD_REDIRECTS)
    (out / "404.html").write_text(
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Truederm by Dr. Rajat</title>'
        '<meta name="robots" content="noindex"><script>(function(){var m=' + redirects + ';'
        'var p=location.pathname.replace(/^\\/+|\\/+$/g,"").toLowerCase().split("/")[0];'
        'location.replace(m[p]||"/");})();</script></head><body><a href="/">Go to Truederm home page</a></body></html>\n',
        encoding="utf-8")
    media = src.parent / "media"
    if media.is_dir():
        shutil.copytree(media, out / "media", dirs_exist_ok=True)
    (out / "CNAME").write_text("truederm.in\n", encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    print(f"built {len(pages)} pages")


if __name__ == "__main__":
    main()
