"""Atom 1.0 XML feed generator for newly discovered art-tech university jobs."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from scraper.safety import sanitize_public_url

ATOM_NS = "http://www.w3.org/2005/Atom"
ET.register_namespace("", ATOM_NS)


def _tag(name: str) -> str:
    return f"{{{ATOM_NS}}}{name}"


def generate_atom_feed(
    jobs: list[dict[str, Any]],
    updated_iso: str,
    site_url: str = "https://github.com",
    max_entries: int = 80,
) -> str:
    """Generate a valid Atom 1.0 XML feed containing active matched non-student jobs."""
    safe_site = sanitize_public_url(site_url) or "https://github.com"

    feed = ET.Element(_tag("feed"))
    ET.SubElement(feed, _tag("id")).text = f"{safe_site.rstrip('/')}/feed.xml"
    ET.SubElement(feed, _tag("title")).text = "KunstTech Jobs — Art & Media University Tech Positions"
    ET.SubElement(feed, _tag("subtitle")).text = (
        "New Media Art, Creative Technologies, Electronics Workshops, AI in Art & Tech/Design "
        "positions across 86 monitored art, design, film, and media universities plus proactive "
        "international discoveries."
    )
    ET.SubElement(feed, _tag("updated")).text = updated_iso
    ET.SubElement(feed, _tag("link"), {"href": safe_site, "rel": "alternate"})
    ET.SubElement(feed, _tag("link"), {"href": f"{safe_site.rstrip('/')}/feed.xml", "rel": "self"})

    eligible = [
        j for j in jobs
        if j.get("status_tier") == "matched" and not j.get("is_student_role", False)
    ]
    eligible.sort(key=lambda j: (j.get("first_seen", ""), j.get("det_score", 0)), reverse=True)

    for job in eligible[:max_entries]:
        safe_link = sanitize_public_url(str(job.get("url", "")))
        if not safe_link:
            continue

        entry = ET.SubElement(feed, _tag("entry"))
        ET.SubElement(entry, _tag("id")).text = f"urn:art-uni-jobs-de:{job.get('job_id', '')}"
        country = str(job.get("country") or "DE")
        uni_short = str(job.get("university_short") or job.get("university_name") or "")
        orig_title = str(job.get("title") or "Untitled Position")
        title_en = str(job.get("title_en") or "").strip()
        display_title = title_en if title_en else orig_title
        prefix = f"[{country} · {uni_short}]" if uni_short else f"[{country}]"
        ET.SubElement(entry, _tag("title")).text = f"{prefix} {display_title}"
        ET.SubElement(entry, _tag("link"), {"href": safe_link, "rel": "alternate"})
        ET.SubElement(entry, _tag("updated")).text = str(job.get("first_seen") or updated_iso)

        author = ET.SubElement(entry, _tag("author"))
        ET.SubElement(author, _tag("name")).text = str(job.get("university_name") or uni_short)

        for cat in job.get("categories") or []:
            ET.SubElement(entry, _tag("category"), {"term": str(cat)})

        parts: list[str] = []
        if job.get("source") == "proactive_discovery":
            parts.append("Proactive discovery")
        if title_en and title_en.lower() != orig_title.lower():
            parts.append(f"Original: {orig_title}")
        if job.get("city"):
            parts.append(f"Location: {job['city']}")
        if job.get("pay_grade"):
            parts.append(f"Pay grade: {job['pay_grade']}")
        if job.get("deadline"):
            parts.append(f"Deadline: {job['deadline']}")
        summary_body = str(job.get("summary_en") or job.get("snippet") or "").strip()
        if summary_body:
            parts.append(summary_body[:360])
        ET.SubElement(entry, _tag("summary")).text = " | ".join(parts)

    ET.indent(feed, space="  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(feed, encoding="unicode") + "\n"
