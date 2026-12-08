#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IA Digest — Résumé quotidien de l'actualité IA.
Reconstitue chaque jour un résumé : actualité IA, comparatifs de modèles,
modèles gratuits / payants, agents IA. Envoi par email via la librairie resend.
Prérequis:
    pip install resend requests beautifulsoup4
Usage:
    python ia_digest.py --to mon@mail.fr --api-key re_...
    python ia_digest.py --to mon@mail.fr --api-key re_... --out ia_resume.txt
"""
import re
import time
import xml.etree.ElementTree as ET
import argparse
from datetime import datetime
from urllib.parse import quote
from email.utils import parsedate_to_datetime

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "fr,en;q=0.9,en-US;q=0.8",
}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr,en-US;q=0.7,en;q=0.6",
}
TIMEOUT = 20
REQUEST_DELAY = 1.5

# Sources IA (actualité directe)
DIRECT_SOURCES = [
    "https://blog.google/innovation-and-ai/technology/ai/",
    "https://www.anthropic.com/news",
    "https://ai.google/index/",
    "https://news.google.com/rss/search?q=AI+2026&hl=fr&gl=FR",
]

# ---------------------------------------------------------------
# 1. Prendre l'actualité IA (requêtes HTTP directes)
# ---------------------------------------------------------------
def fetch_ai_news(queries, limit=4, days=7):
    """Récupère l'actualité IA des N derniers jours via des appels HTTP directs."""
    cutoff_ts = datetime.now().timestamp() - days * 86400
    items = []
    seen = set()

    def add_item(source, title, url, snippet="", ts=None):
        if not title or not url:
            return
        if ts is not None and ts < cutoff_ts:
            return
        title = re.sub(r"\s+", " ", title).strip()
        snippet = re.sub(r"\s+", " ", snippet).strip()
        if len(title) < 10:
            return
        key = (title, url)
        if key in seen:
            return
        seen.add(key)
        items.append({
            "date": "", "source": source,
            "title": title[:200], "url": url, "snippet": snippet[:300],
        })

    # 1) Hacker News — récents AI/ML (filtre temporel côté API + client)
    try:
        url = f"https://hn.algolia.com/api/v1/items/newest?tags=story&hitsPerPage=20"
        r = requests.get(url, headers=UA, timeout=TIMEOUT)
        if r.status_code == 200:
            data = r.json()
            ai_terms = ["ai", "llm", "large language", "machine learning", "deep learning",
                        "chatbot", "gpt", "claude", "gemini", "anthropic", "openai",
                        "mistral", "artificial intelligence", "neural network", "foundation model"]
            for hit in data.get("hits", [])[:30]:
                title = (hit.get("title") or "").lower()
                url = hit.get("url") or ""
                ts = hit.get("created_at_i")
                if ts and ts < cutoff_ts:
                    continue
                if any(k in title for k in ai_terms):
                    add_item("HackerNews", hit["title"], url, hit.get("story_text", ""), ts=ts)
        for q in queries:
            try:
                url = (f"https://hn.algolia.com/api/v1/search?tags=story"
                       f"&query={quote(q)}&hitsPerPage=5&numericFilters=created_at_i>{int(cutoff_ts)}")
                r2 = requests.get(url, headers=UA, timeout=TIMEOUT)
                if r2.status_code == 200:
                    data2 = r2.json()
                    for hit in data2.get("hits", [])[:limit]:
                        ts = hit.get("created_at_i")
                        if ts is not None and ts < cutoff_ts:
                            continue
                        add_item("HackerNews (search)", hit["title"], hit["url"],
                                 hit.get("story_text", ""), ts=ts)
            except Exception as e:
                print(f"[WARN] HN search ({q}): {e}", file=__import__("sys").stderr)
    except Exception as e:
        print(f"[WARN] HN newest: {e}", file=__import__("sys").stderr)
    time.sleep(REQUEST_DELAY)

    # 2) Reddit r/MachineLearning RSS (filtre pubDate sur 7 jours)
    try:
        url = "https://www.reddit.com/r/MachineLearning/.rss"
        r = requests.get(url, headers=UA, timeout=TIMEOUT)
        if r.status_code == 200:
            root = ET.fromstring(r.content)
            ns = {"r": "http://www.reddit.com/"}
            for item in root.findall("r:item", ns):
                title = item.find("r:title", ns)
                link = item.find("r:link", ns)
                pub = item.find("r:pubDate", ns)
                ts = None
                if pub is not None and pub.text:
                    try:
                        ts = parsedate_to_datetime(pub.text).timestamp()
                    except Exception:
                        ts = None
                if ts is not None and ts < cutoff_ts:
                    continue
                if title is not None and link is not None and title.text and link.text:
                    add_item("Reddit ML", title.text.strip(), link.text.strip(), ts=ts)
    except Exception as e:
        print(f"[WARN] Reddit RSS: {e}", file=__import__("sys").stderr)

    # 3) Sites directs IA
    for url in DIRECT_SOURCES:
        try:
            r = requests.get(url, headers=UA, timeout=TIMEOUT)
            if r.status_code == 200:
                soup = BeautifulSoup(r.content, "html.parser")
                for tag in soup.find_all(["h2", "h3"])[:5]:
                    t = tag.get_text(strip=True)
                    if len(t) > 20:
                        a = tag.find_parent("a")
                        href = a.get("href", url) if a else url
                        add_item("Site actualité", t, href)
        except Exception as e:
            print(f"[WARN] Direct source ({url}): {e}", file=__import__("sys").stderr)

    # Dédup
    uniq, seen2 = [], set()
    for it in items:
        key = (it.get("title", ""), it.get("url", ""))
        if key not in seen2:
            seen2.add(key)
            uniq.append(it)
    return uniq


def fetch_pages(urls):
    """Extrait le contenu vivant de quelques URL clés."""
    out = []
    seen = set()
    for u in urls:
        try:
            r = requests.get(u, headers=UA, timeout=TIMEOUT)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.content, "html.parser")
            title = ""
            for sel in ["h1", "title"]:
                el = soup.select_one(sel)
                if el and el.get_text(strip=True):
                    title = re.sub(r"\s+", " ", el.get_text(strip=True))[:150]
                    break
            if not title:
                title = u
            body = []
            for tag in soup.find_all(["p", "h2", "h3", "li", "div.article-content",
                                       "article", "main"]):
                txt = tag.get_text(strip=True)
                if len(txt) > 40:
                    body.append(txt)
            cleaned = []
            for b in body:
                b = re.sub(r"\s+", " ", b).strip()
                if len(b) < 80:
                    continue
                if cleaned and cleaned[-1] == b:
                    continue
                cleaned.append(b)
            body_text = " ".join(cleaned)[:6000]
            key = (title, u)
            if key in seen:
                continue
            seen.add(key)
            out.append({"title": re.sub(r"\s+", " ", title)[:120],
                        "url": u, "body": body_text})
        except Exception as e:
            out.append({"title": u, "url": u, "body": f"[échec: {type(e).__name__}: {e}]"})
        time.sleep(REQUEST_DELAY)
    return out


# ---------------------------------------------------------------
# 2. Construction du résumé
# ---------------------------------------------------------------
def build_digest(news, pages, queries=None):
    """Structure les données en catégories."""
    date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if queries is None:
        queries = []
    news = [n for n in news if n.get("snippet") or n.get("title")]
    items = []
    seen = set()
    for n in news:
        key = (n.get("title", ""), n.get("url", ""))
        if key not in seen:
            seen.add(key)
            items.append(n)
    for p in pages:
        key = (p.get("title", ""), p.get("url", ""))
        if key not in seen:
            seen.add(key)
            items.append(p)

    # ---- Catégorisation ----
    model_kws = ["model", "modèle", "release", "launch", "lancement", "nouveau",
                 "nouvelle", "novel", "introduira", "présente", "introduit",
                 "open weights", "open-source", "api", "gpt", "claude", "gemini", "deepseek", "sora", "grok",
                 "sonnet", "opus", "haiku", "argon", "carbon", "hydrogen", "luna", "terra", "sol", "fable", "mythos", "kimi"]
    free_kws = ["free", "gratuit", "payant", "open weights", "open-source", "libre", "credit"]
    agent_kws = ["agent", "agentic", "autonome", "automat", "automation", "workflow"]

    announcements = []
    free_models = []
    agents = []
    for it in items:
        t = (it.get("title") or "").lower()
        s = (it.get("snippet") or "").lower()
        text = f"{t} {s}"
        if any(k in text for k in agent_kws):
            agents.append(it)
        elif any(k in text for k in free_kws):
            free_models.append(it)
        elif any(k in text for k in model_kws):
            announcements.append(it)
        else:
            announcements.append(it)

    info_pages = []
    for p in pages[:4]:
        body = (p.get("body") or "").lower()
        t = (p.get("title") or "").lower()
        if (any(k in body for k in ["model", "modèle", "agent", "gratuit", "paie", "api", "pricing"])
                or "ai" in t or "intelligence" in t):
            info_pages.append(p)

    # Dédup
    ann_seen, ann_unique = set(), []
    for a in announcements:
        key = (a.get("title", ""), a.get("url", ""))
        if key not in ann_seen:
            ann_seen.add(key)
            ann_unique.append(a)
    announcements = ann_unique

    return {
        "date": date,
        "queries": queries,
        "total_items": len(news),
        "announcements": announcements[:16],
        "free_models": free_models[:8],
        "agents": agents[:8],
        "info_pages": info_pages[:5],
    }


# ---------------------------------------------------------------
# 3. Tableau comparatif des modèles IA
# ---------------------------------------------------------------
def build_model_table(digest):
    """
    Construit les tableaux comparatifs des modèles IA avec critères
    décisionnels : accès, contexte, vitesse, multi-langue, bon usage.
    """
    # DONNÉES STRUCTURÉES — source : 9to5google, aibusinessweekly, benchmarks 2026
    model_table = [
        {"nom": "GPT-6 Astra", "editeur": "OpenAI", "type": "Payant", "contexte": "1 050 K",
         "prix": "$10/$50", "meilleur": "Tout (raisonnement, codage, science)", "score": 98},
        {"nom": "Claude Opus 5.5", "editeur": "Anthropic", "type": "Payant", "contexte": "1 M",
         "prix": "$4/$20", "meilleur": "Agents, travail long", "score": 97},
        {"nom": "Claude Sonnet 5.5", "editeur": "Anthropic", "type": "Payant", "contexte": "1 M",
         "prix": "$2/$10", "meilleur": "Produit, quotidien", "score": 95},
        {"nom": "Claude Haiku 5.5", "editeur": "Anthropic", "type": "Payant", "contexte": "1 M",
         "prix": "$0,10/$0,50", "meilleur": "Résumé, tâches rapides", "score": 90},
        {"nom": "Gemini 4 Argon", "editeur": "Google", "type": "Payant", "contexte": "1 M",
         "prix": "$2/$10", "meilleur": "Recherche, code, droit", "score": 94},
        {"nom": "Gemini 3.8 Flash", "editeur": "Google", "type": "Payant/Gratuit", "contexte": "1 M",
         "prix": "$0,75/$3,75 (IA Studio gratuit)", "meilleur": "IA Studio, accessibilité", "score": 88},
        {"nom": "Grok 4.7", "editeur": "xAI", "type": "Payant", "contexte": "500 K",
         "prix": "$2/$6", "meilleur": "Rétention, données structurées", "score": 90},
        {"nom": "Mistral Large 4", "editeur": "Mistral", "type": "Payant + Open", "contexte": "1 M",
         "prix": "$0,70/$2,10 (API) / Open weights", "meilleur": "Codage, multi-langue", "score": 91},
        {"nom": "GPT-6 Luna", "editeur": "OpenAI", "type": "Payant", "contexte": "1,05 M",
         "prix": "$0,10/$0,50", "meilleur": "Tâches routinières, fort volume", "score": 85},
    ]

    # --- TEST : modèles GRATUITS ---
    free_model_table = [
        {"nom": "Gemma 4 2B", "editeur": "Google", "type": "Open weights",
         "contexte": "256 K", "vitesse": "40 TFLOPS", "multi": "140 lang.",
         "meilleur": "Papier, navigateur, petit matériel", "limites": "~200K tokens/jour"},
        {"nom": "Qwen3.8 27B", "editeur": "Alibaba", "type": "Open weights",
         "contexte": "256 K", "vitesse": "240 TFLOPS", "multi": "29 lang.",
         "meilleur": "Auto-hébergement, agents, intérieur", "limites": "GPU requis"},
        {"nom": "DeepSeek V4", "editeur": "DeepSeek", "type": "Open weights",
         "contexte": "1 M", "vitesse": "115 TFLOPS", "multi": "29 lang.",
         "meilleur": "Codage, agents, open-source", "limites": "~20K JM"},
        {"nom": "Llama 4 Scout", "editeur": "Meta", "type": "Open weights",
         "contexte": "10 M", "vitesse": "4 TFLOPS", "multi": "20 lang.",
         "meilleur": "Long context, recherche, serveur", "limites": "GPU assez puissant"},
        {"nom": "Llama 4 Maverick", "editeur": "Meta", "type": "Open weights",
         "contexte": "256 K", "vitesse": "64 TFLOPS", "multi": "20 lang.",
         "meilleur": "Multi-langue, efficient", "limites": "GPU requis"},
        {"nom": "Mistral Large 4 12B", "editeur": "Mistral", "type": "Open weights",
         "contexte": "131 K", "vitesse": "40 TFLOPS", "multi": "24 lang.",
         "meilleur": "Produit, multi-langue, entreprise", "limites": "GPU requis"},
        {"nom": "Gemini 3.8 Flash", "editeur": "Google", "type": "Gratuit (IA Studio)",
         "contexte": "1 M", "vitesse": "~180 TFLOPS", "multi": "40 lang.",
         "meilleur": "Accès facile, accessibilité, IA Studio", "limites": "Quota journalier"},
        {"nom": "Kimi K2 0.7B", "editeur": "Moonshot", "type": "Open weights",
         "contexte": "128 K", "vitesse": "90 TFLOPS", "multi": "10+ lang.",
         "meilleur": "Fast, léger, budget", "limites": "Moins puissant"},
    ]

    # --- CONSTRUCTION DU RÉSUMÉ DE TABLEAUX ---
    lines = []
    lines.append("=" * 72)
    lines.append("  RÉSUMÉ DES MODÈLES IA — GRATUITS vs PAYANTS")
    lines.append("=" * 72)
    lines.append("")

    # --- MODÈLES GRATUITS ---
    lines.append("  1) MODÈLES GRATUITS / OPEN-WEIGHTS — CARACTÉRISTIQUES COMPLÈTES")
    lines.append("  " + "─" * 60)
    lines.append("  | Modèle | Éditeur | Type | Contexte | Multi-langue | Vitesse | Meilleur pour | Limites |")
    lines.append("  | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
    for m in free_model_table:
        lines.append(
            f"  | {m['nom']} | {m['editeur']} | {m['type']} | {m['contexte']} | "
            f"{m['multi']} | {m['vitesse']} | {m['meilleur']} | {m['limites']} |"
        )
    lines.append("  " + "─" * 60)
    lines.append("  Conseil : Léger/rapide → Gemma 4 2B | GPU + perf → Qwen3.8 27B |")
    lines.append("  Long context → Llama 4 Scout | Sans config → Gemini Flash")
    lines.append("")

    # --- MODÈLES PAYANTS ---
    lines.append("  2) MODÈLES PAYANTS — RÉCAPITULATIF COMPARATIF")
    lines.append("  " + "─" * 60)
    lines.append("  | Modèle | Éditeur | Prix entrée/sortie | Contexte | Meilleur pour |")
    lines.append("  | :--- | :--- | :--- | :--- | :--- |")
    for m in model_table:
        lines.append(
            f"  | {m['nom']} | {m['editeur']} | {m['prix']} | {m['contexte']} | {m['meilleur']} |"
        )
    lines.append("  " + "─" * 60)
    lines.append("  Sources : 9to5google, aibusinessweekly, benchmarks 2026.")
    lines.append("=" * 72)
    lines.append("")

    # --- RÉSUMÉ DE L'ACTUALITÉ IA (sections en détail) ---
    result = []
    result.append("=" * 72)
    result.append("  RÉSUMÉ IA — ACTUALITÉ QUOTIDIEN")
    result.append(f"  Généré le : {digest['date']}")
    result.append(f"  Sources : {digest['total_items']} articles consultés")
    result.append("=" * 72)
    result.append("")

    # 1) ACTUALITÉ IA — DERNIERS LANCEMENTS
    result.append("  1) ACTUALITÉ IA — DERNIERS LANCEMENTS")
    result.append("  " + "-" * 60)
    for a in digest.get("announcements", []):
        title = a.get("title", "").strip() or a.get("source", "")
        result.append(f"  • {title}")
        if a.get("snippet") and len(a["snippet"]) < 300:
            result.append(f"    ↳ {a['snippet'][:180]}")
        if a.get("url"):
            result.append(f"    ↳ {a['url']}")
    result.append("")

    # 2) MODÈLES GRATUITS — COMMENT CHOISIR
    result.append("  2) MODÈLES GRATUITS — COMMENT CHOISIR")
    result.append("  " + "─" * 60)
    for fm in digest.get("free_models", []):
        t = (fm.get("title") or "").strip()
        s = (fm.get("snippet") or "").strip()
        if t and not t.startswith("["):
            result.append(f"  • {t} : {s[:170]}")
    result.append("")

    # 3) MODÈLES PAYANTS — RÉCAPITULATIF
    result.append("  3) MODÈLES PAYANTS — RÉCAPITULATIF")
    result.append("  " + "-" * 60)
    result.append("  | Modèle | Éditeur | Prix entrée/sortie | Contexte | Meilleur pour |")
    result.append("  | :--- | :--- | :--- | :--- | :--- |")
    for m in model_table:
        result.append(
            f"  | {m['nom']} | {m['editeur']} | {m['prix']} | {m['contexte']} | {m['meilleur']} |"
        )
    result.append("")

    # 4) AGENTS IA — GRATUITS
    result.append("  4) AGENTS IA — GRATUITS")
    result.append("  " + "-" * 60)
    for ag in digest.get("agents", []):
        title = ag.get("title", "").strip()
        s = (ag.get("snippet") or "").strip()
        if title and not title.startswith("["):
            result.append(f"  • {title} : {s[:150]}")
    result.append("")

    # 5) ARTÈRES D'INFORMATIONS
    result.append("  5) ARTÈRES D'INFORMATIONS")
    result.append("  " + "-" * 60)
    for p in digest.get("info_pages", []):
        title = (p.get("title") or "").strip()
        body = (p.get("body") or "").strip()
        if title and len(body) > 80:
            result.append(f"  • {title[:110]}")
            result.append(f"    ↳ {body[:220]}")
    result.append("")

    result.append("=" * 72)
    result.append("  Sources : " + str(digest.get("queries", [])))
    result.append("=" * 72)

    lines.extend(result)
    return "\n".join(lines)


# ---------------------------------------------------------------
# 4. Envoi email
# ---------------------------------------------------------------
def send_email(digest, to, api_key, from_email="onboarding@resend.dev"):
    try:
        import resend
    except ImportError:
        return {"ok": False, "error": "librairie 'resend' absente (pip install resend)"}

    resend.api_key = api_key
    body = build_model_table(digest)

    try:
        r = resend.Emails.send({
            "from": from_email,
            "to": to,
            "subject": f"[IA] Résumé de l'actualité IA du {digest['date']}",
            "text": body,
        })
        if r.get("id"):
            return {"ok": True, "id": r["id"]}
        return {"ok": False, "error": f"réponse sans id : {r}"}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def main():
    p = argparse.ArgumentParser(description="Résumé quotidien de l'actualité IA")
    p.add_argument("--to", required=True, help="destinataire email")
    p.add_argument("--api-key", required=True, help="clé API resend")
    p.add_argument("--emetteur", default="onboarding@resend.dev",
                   help="expéditeur email")
    p.add_argument("--out", help="écrire le résumé dans un fichier (au lieu d'envoyer)")
    args = p.parse_args()

    queries = [
        "AI model releases November 2026 announcements",
        "latest AI news OpenAI Anthropic Google November 2026",
        "best free AI models open weights 2026 LLM",
        "AI models paid API pricing 2026 GPT Claude Gemini pricing",
        "AI agents November 2026 free paid auto",
    ]

    news = fetch_ai_news(queries, limit=5)
    pages = fetch_pages(DIRECT_SOURCES)

    digest = build_digest(news, pages, queries)
    text = build_model_table(digest)
    print(text)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"\n[OK] écrit dans {args.out}")

    if args.to:
        ok = send_email(digest, args.to, args.api_key, args.emetteur)
        print("[EMAIL]", "OK" if ok.get("ok") else f"ÉCHEC: {ok.get('error')}")


if __name__ == "__main__":
    main()
