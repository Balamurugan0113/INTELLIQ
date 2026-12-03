"""
Grounded live-page context builder and retriever for INTELLIQ AI.
Converts the live webpage snapshot sent by the browser into structured,
query-relevant context blocks without any hardcoded static Q&A answers.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "give", "has", "have", "hello", "help", "hey", "hi", "how",
    "i", "in", "is", "it", "list", "me", "my", "of", "on", "or", "please",
    "show", "tell", "that", "the", "their", "them", "there", "these", "they",
    "this", "to", "us", "what", "when", "where", "which", "who", "will", "with",
    "you", "your", "about", "info", "details", "currently", "listed"
}


def tokenize(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9@._+-]+", (text or "").lower()))
    return {t for t in tokens if len(t) > 1 and t not in STOPWORDS}


def save_snapshot(snapshot_path: str, page_context: dict[str, Any]) -> None:
    if not snapshot_path or not page_context:
        return
    try:
        path = Path(snapshot_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(page_context, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def load_snapshot(snapshot_path: str) -> dict[str, Any] | None:
    if not snapshot_path:
        return None
    try:
        path = Path(snapshot_path)
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return None


def _format_dom_sections(page_context: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for sec in page_context.get("sections") or []:
        sec_id = (sec.get("id") or sec.get("title") or "section").lstrip("#")
        title = sec.get("title") or sec_id.upper()
        text = (sec.get("text") or "").strip()
        links = sec.get("links") or []
        link_lines = []
        for lk in links:
            lbl = (lk.get("label") or "").strip()
            href = (lk.get("href") or "").strip()
            if href:
                link_lines.append(f"  - {lbl or 'Link'}: {href}")
        block = f"=== {title} ===\n{text}"
        if link_lines:
            block += "\nLinks:\n" + "\n".join(link_lines)
        out[sec_id] = block
    return out


def _format_events_block(events: list[dict[str, Any]], query_lower: str = "") -> str:
    if not events:
        return "=== LIVE EVENTS ===\nNo events are currently listed on the page."
    lines = [f"=== ALL LIVE WEBSITE EVENTS ({len(events)} total) ==="]
    for idx, ev in enumerate(events, start=1):
        title = ev.get("title", "Untitled Event")
        meta = [
            ev.get("type", ""),
            ev.get("date", ""),
            ev.get("time", ""),
            ev.get("venue", ""),
        ]
        meta_str = " | ".join(m for m in meta if m)
        # Include fullDetails only if this specific event is mentioned; otherwise keep concise 1-line summary
        title_words = [w for w in tokenize(title) if len(w) > 2]
        is_matched = any(w in query_lower for w in title_words)
        desc = (ev.get("fullDetails") if is_matched else ev.get("description")) or ev.get("description") or ""
        desc = desc.strip()[:220 if is_matched else 110]
        line = f"{idx}. {title} ({meta_str})"
        if desc:
            line += f" — {desc}"
        lines.append(line)
    return "\n".join(lines)


def _format_posters_block(posters: list[dict[str, Any]]) -> str:
    if not posters:
        return ""
    lines = [f"=== LIVE WEBSITE POSTERS ({len(posters)} total) ==="]
    for idx, p in enumerate(posters, start=1):
        desc = (p.get("description") or p.get("fullDetails") or "").strip()
        line = f"{idx}. {p.get('title', 'Poster')} ({p.get('category', 'General')}, Date: {p.get('date', 'N/A')})"
        if desc:
            line += f" — {desc}"
        lines.append(line)
    return "\n".join(lines)


def _format_academic_and_staff(members: dict[str, Any]) -> str:
    lines: list[str] = []
    academics = members.get("academicCoordinators") or []
    if academics:
        lines.append("=== ACADEMIC COORDINATORS (ALL BATCHES) ===")
        for ac in academics:
            lines.append(f"- {ac.get('position')}: {ac.get('name')}")

    staff_by_batch = members.get("staffCoordinatorsByBatch") or {}
    if staff_by_batch:
        lines.append("=== STAFF COORDINATORS ===")
        for batch, slist in staff_by_batch.items():
            formatted = ", ".join(f"{s.get('name')} ({s.get('position')})" for s in slist)
            lines.append(f"- Batch {batch}: {formatted}")

    return "\n".join(lines)


def _format_board_batch(batch: str, blist: list[dict[str, Any]], is_active: bool) -> str:
    header = f"=== STUDENT BOARD MEMBERS — BATCH {batch}" + (" (CURRENT ACTIVE BATCH) ===" if is_active else " ===")
    lines = [header]
    for m in blist:
        lines.append(f"- {m.get('role')}: {m.get('name')}")
    return "\n".join(lines)


def _find_direct_matches(query: str, page_context: dict[str, Any], included_blocks: set[str]) -> str:
    q_tokens = tokenize(query)
    if not q_tokens:
        return ""

    hits: list[str] = []
    members = page_context.get("members") or {}

    if "academic_and_staff" not in included_blocks:
        for ac in members.get("academicCoordinators") or []:
            hay = f"{ac.get('name', '')} {ac.get('position', '')}".lower()
            if any(t in hay for t in q_tokens):
                hits.append(f"[Academic Coordinator] {ac.get('position')}: {ac.get('name')}")
        for batch, slist in (members.get("staffCoordinatorsByBatch") or {}).items():
            for s in slist:
                hay = f"{s.get('name', '')} {s.get('position', '')}".lower()
                if any(t in hay for t in q_tokens):
                    hits.append(f"[Staff Coordinator | Batch {batch}] {s.get('name')} — {s.get('position')}")

    for batch, blist in (members.get("boardMembersByBatch") or {}).items():
        if f"board_{batch}" in included_blocks:
            continue
        for m in blist:
            hay = f"{m.get('name', '')} {m.get('role', '')}".lower()
            if any(t in hay for t in q_tokens):
                hits.append(f"[Board Member | Batch {batch}] {m.get('role')}: {m.get('name')}")

    if "events" not in included_blocks:
        for ev in page_context.get("events") or []:
            hay = f"{ev.get('title', '')} {ev.get('type', '')} {ev.get('venue', '')} {ev.get('description', '')}".lower()
            if any(t in hay for t in q_tokens):
                hits.append(
                    f"[Event] {ev.get('title')} ({ev.get('type')}, Date: {ev.get('date')}, Time: {ev.get('time')}, Venue: {ev.get('venue')}): {ev.get('fullDetails') or ev.get('description')}"
                )

    if not hits:
        return ""

    unique_hits = list(dict.fromkeys(hits))[:10]
    return "=== ADDITIONAL DIRECT MATCHES ===\n" + "\n".join(unique_hits)


def build_grounded_context(
    query: str,
    history: list[dict[str, str]],
    page_context: dict[str, Any],
) -> tuple[str, list[str]]:
    """
    Splits the live page cleanly by topic and selects all relevant sections
    so multi-part questions receive every required section within CPU budget.
    """
    combined_query = query
    if history:
        recent_user = " ".join(
            (m.get("text") or "") for m in history[-2:] if m.get("role") == "user"
        )
        if len(query.split()) <= 5 and recent_user:
            combined_query = f"{recent_user} {query}".strip()

    q_lower = combined_query.lower()
    q_tokens = tokenize(combined_query)

    dom_sections = _format_dom_sections(page_context)
    members = page_context.get("members") or {}
    events = page_context.get("events") or []
    posters = page_context.get("posters") or []
    achievements = page_context.get("achievements") or {}
    support = page_context.get("supportDonation") or {}

    candidate_blocks: dict[str, tuple[float, str]] = {}

    # 1a. Hero & About
    about_parts = [dom_sections.get("home", ""), dom_sections.get("about", "")]
    about_text = "\n\n".join(p for p in about_parts if p)
    about_score = 1.5
    if any(k in q_lower for k in ("about", "intelliq", "what is", "motto", "focus", "culture", "stats", "tagline", "department")):
        about_score += 9.5
    candidate_blocks["about"] = (about_score, about_text)

    # 1b. Vision & Mission
    vision_text = dom_sections.get("vision", "")
    if vision_text:
        vision_score = 1.0
        if any(k in q_lower for k in ("vision", "mission", "goal", "motto", "objective")):
            vision_score += 12.0
        candidate_blocks["vision"] = (vision_score, vision_text)

    # 2. Contact & Support
    contact_parts = [dom_sections.get("contact", ""), dom_sections.get("footer", "")]
    if support:
        contact_parts.append(
            f"=== SUPPORT / DONATION ===\nTitle: {support.get('title')}\nUPI ID: {support.get('upiId')}\nDetails: {support.get('instructions')}"
        )
    if dom_sections.get("collaborators"):
        contact_parts.append(dom_sections["collaborators"])
    contact_text = "\n\n".join(p for p in contact_parts if p)
    contact_score = 1.0
    if any(k in q_lower for k in ("contact", "email", "mail", "phone", "location", "map", "address", "instagram", "linkedin", "reach", "connect", "upi", "pay", "donate", "support", "qr", "collaborator", "social")):
        contact_score += 11.0
    candidate_blocks["contact_and_support"] = (contact_score, contact_text)

    # 3. Events
    events_text = _format_events_block(events, q_lower)
    events_score = 0.8 + 1.5 * sum(1 for t in q_tokens if t in events_text.lower())
    if any(k in q_lower for k in ("event", "events", "workshop", "session", "symposium", "infest", "internship", "industrial", "visit", "power bi", "github", "rag", "rpa", "uipath", "placement", "training", "schedule", "program", "bootcamp")):
        events_score += 11.5
    candidate_blocks["events"] = (events_score, events_text)

    # 4. Posters
    posters_text = _format_posters_block(posters)
    if posters_text:
        posters_score = 0.3 + 1.0 * sum(1 for t in q_tokens if t in posters_text.lower())
        if any(k in q_lower for k in ("poster", "posters", "carousel")):
            posters_score += 10.0
        candidate_blocks["posters"] = (posters_score, posters_text)

    # 5. Achievements
    ach_text = (
        f"=== STUDENT ACHIEVEMENTS ===\n"
        f"Gallery Count: {achievements.get('totalPhotos', 0)} achievement photos showcased in the gallery on the page.\n"
        f"Note: {achievements.get('galleryType', '')}"
    )
    ach_score = 0.3
    if any(k in q_lower for k in ("achievement", "achievements", "photo", "photos", "gallery", "prize", "rank", "winner")):
        ach_score += 10.0
    candidate_blocks["achievements"] = (ach_score, ach_text)

    # 6. Academic & Staff Coordinators
    acad_staff_text = _format_academic_and_staff(members)
    if acad_staff_text:
        as_score = 0.8 + 1.6 * sum(1 for t in q_tokens if t in acad_staff_text.lower())
        if any(k in q_lower for k in ("principal", "dean", "hod", "head", "academic", "staff", "coordinator", "faculty", "mentor", "advisor", "professor", "sangeetha", "kottiswaran", "baskaran", "prakaash", "kayal", "shampavi", "team", "leadership")):
            as_score += 10.5
        candidate_blocks["academic_and_staff"] = (as_score, acad_staff_text)

    # 7. Student Board Members per batch (explicitly distinguish requested batch)
    active_batch = members.get("activeSelectedBatch") or "2026-27"
    board_by_batch = members.get("boardMembersByBatch") or {}
    mentions_2025 = "2025" in q_lower or "old" in q_lower
    mentions_2026 = "2026" in q_lower or "2027" in q_lower or "current" in q_lower

    for batch, blist in board_by_batch.items():
        b_text = _format_board_batch(batch, blist, is_active=(batch == active_batch))
        b_score = 0.5 + 1.2 * sum(1 for t in q_tokens if t in b_text.lower())
        is_member_q = any(k in q_lower for k in ("member", "members", "board", "team", "leader", "leadership", "president", "vice president", "secretary", "treasurer", "editor", "pro", "design", "creative", "technical", "documentation", "executive"))

        if is_member_q:
            b_score += 6.0

        if batch in q_lower or ("2025" in q_lower and "2025" in batch) or ("2026" in q_lower and "2026" in batch):
            b_score += 14.0
        elif mentions_2026 and not mentions_2025 and "2025" in batch:
            b_score -= 6.0
        elif mentions_2025 and not mentions_2026 and "2026" in batch:
            b_score -= 6.0
        elif is_member_q and batch == active_batch:
            b_score += 4.0

        candidate_blocks[f"board_{batch}"] = (b_score, b_text)

    ranked = sorted(candidate_blocks.items(), key=lambda kv: kv[1][0], reverse=True)
    selected_sections: list[str] = []
    selected_texts: list[str] = []
    included_set: set[str] = set()
    total_chars = 0
    char_budget = 3400

    for sec_name, (score, text) in ranked:
        if not text:
            continue
        if len(selected_texts) == 0 or (score >= 4.0 and total_chars + len(text) <= char_budget):
            selected_sections.append(sec_name)
            included_set.add(sec_name)
            selected_texts.append(text)
            total_chars += len(text)
        elif len(selected_texts) < 2 and total_chars + len(text) <= char_budget:
            selected_sections.append(sec_name)
            included_set.add(sec_name)
            selected_texts.append(text)
            total_chars += len(text)

    direct_matches = _find_direct_matches(combined_query, page_context, included_set)
    if direct_matches and total_chars + len(direct_matches) <= 4000:
        selected_sections.append("direct_matches")
        selected_texts.append(direct_matches)

    return "\n\n".join(selected_texts), selected_sections
