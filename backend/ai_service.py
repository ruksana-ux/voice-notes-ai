import os
import re
import json
from uuid import uuid4
from datetime import datetime, timedelta, timezone
import requests
from dotenv import load_dotenv

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")


def format_timestamped_transcript(transcript: str, utterances: list = None) -> str:
    """Formats utterances into a readable transcript with timestamps and speaker tags."""
    if utterances:
        lines = []
        for u in utterances:
            start_val = u.get("start", 0.0)
            speaker = u.get("speaker", "Speaker 1")
            text = u.get("text", "")
            lines.append(f"[{start_val:.1f}s] {speaker}: {text}")
        return "\n".join(lines)
    return f"[0.0s] Speaker 1: {transcript}"


def normalize_deadline(raw_deadline: str, base_date_str: str = None) -> str:
    """Normalizes relative deadlines (e.g. 'tomorrow', 'by Friday') against a base date."""
    if not raw_deadline or raw_deadline.lower() in ["none", "no deadline", "n/a", ""]:
        return "No deadline"

    raw_lower = raw_deadline.lower().strip()

    try:
        if base_date_str:
            clean_iso = base_date_str.replace("Z", "+00:00")
            base_dt = datetime.fromisoformat(clean_iso)
        else:
            base_dt = datetime.now(timezone.utc)
    except Exception:
        base_dt = datetime.now(timezone.utc)

    weekdays = {
        "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
        "friday": 4, "saturday": 5, "sunday": 6
    }

    if "tomorrow" in raw_lower:
        target = base_dt + timedelta(days=1)
        return target.strftime("%A, %b %d")
    elif "today" in raw_lower or "eod" in raw_lower:
        return base_dt.strftime("%A, %b %d (EOD)")
    elif "next week" in raw_lower:
        target = base_dt + timedelta(days=7)
        return f"Next Week (by {target.strftime('%b %d')})"

    for day_name, day_idx in weekdays.items():
        if day_name in raw_lower:
            days_ahead = (day_idx - base_dt.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            target = base_dt + timedelta(days=days_ahead)
            return target.strftime(f"{day_name.capitalize()}, %b %d")

    return raw_deadline.strip()


def format_pending_commitments_context(pending_commitments: list) -> str:
    """Formats prior pending commitments for the LLM prompt to detect fulfilment."""
    if not pending_commitments:
        return "None (No prior pending commitments)"
    lines = []
    for pc in pending_commitments:
        cid = pc.get("id", "")
        txt = pc.get("commitment_text") or pc.get("task", "")
        owner = pc.get("owner", "Unknown")
        mt = pc.get("note_title", "Prior Meeting")
        lines.append(f"- [ID: {cid}] (Meeting: \"{mt}\" | Owner: {owner}): \"{txt}\"")
    return "\n".join(lines)


def build_extraction_prompt(formatted_transcript: str, pending_commitments: list = None) -> str:
    pending_ctx = format_pending_commitments_context(pending_commitments)
    return f"""You are an expert executive meeting assistant specialized in Decision and Commitment Tracking.
Analyze this timestamped voice transcript and extract:

1. "summary": A concise 2-3 sentence executive summary of key discussions, decisions, and outcomes.
2. "commitments": A list of extracted items, strictly distinguishing between:
   - "item_type": "decision" (agreed choices, approvals, consensus, policies, or resolutions)
   - "item_type": "commitment" (assigned action items, deliverables, promises, or tasks)

For each item include:
- "task": Concise description of the decision or commitment.
- "owner": The person or speaker assigned/responsible (e.g. "Speaker 2", "Alice", or "Team" for group decisions).
- "speaker": The speaker label who stated it (e.g. "Speaker 1").
- "item_type": "decision" OR "commitment".
- "deadline": Stated deadline or timeframe (e.g., "by Friday", "tomorrow", "before EOD", or "No deadline").
- "status": "pending" for open commitments; "fulfilled" for decisions or already completed items.
- "start_time": float (start timestamp in seconds).
- "end_time": float (end timestamp in seconds).

3. "fulfilled_commitment_ids": Inspect the list of previously pending commitments below. If the discussion in today's transcript confirms that any of these prior commitments have been completed, delivered, or resolved, return their IDs in this list.

Previously Pending Commitments:
{pending_ctx}

Timestamped Transcript:
\"\"\"{formatted_transcript}\"\"\"

Format your output as strict JSON with keys:
"summary": string,
"commitments": list of objects,
"fulfilled_commitment_ids": list of strings (IDs from the previously pending commitments list)

Example Output:
{{
  "summary": "Speaker 1 reviewed the timeline and the team approved the new design. Speaker 2 agreed to deliver the budget report.",
  "commitments": [
    {{
      "task": "Approved the new product design system",
      "owner": "Team",
      "speaker": "Speaker 1",
      "item_type": "decision",
      "deadline": "No deadline",
      "status": "fulfilled",
      "start_time": 4.5,
      "end_time": 9.2
    }},
    {{
      "task": "Deliver the finalized budget report",
      "owner": "Speaker 2",
      "speaker": "Speaker 2",
      "item_type": "commitment",
      "deadline": "by Friday",
      "status": "pending",
      "start_time": 12.0,
      "end_time": 18.5
    }}
  ],
  "fulfilled_commitment_ids": []
}}
Do NOT wrap in markdown code blocks if possible, return raw valid JSON.
"""


def extract_with_gemini(formatted_transcript: str, api_key: str, pending_commitments: list = None):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    prompt = build_extraction_prompt(formatted_transcript, pending_commitments)
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}
    }
    resp = requests.post(url, json=payload, timeout=25)
    resp.raise_for_status()
    data = resp.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    return json.loads(text)


def extract_with_groq(formatted_transcript: str, api_key: str, pending_commitments: list = None):
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    prompt = build_extraction_prompt(formatted_transcript, pending_commitments)
    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "temperature": 0.2
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=25)
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    return json.loads(content)


def extract_rule_based(transcript: str, deepgram_summary: str = None, utterances: list = None, pending_commitments: list = None, base_date_str: str = None):
    """
    Upgraded intelligent NLP fallback when no external LLM API key is configured.
    Detects Decisions vs Commitments, Owners, Deadlines, and Prior Commitment Fulfilment.
    """
    commitments = []
    fulfilled_ids = []

    decision_triggers = [
        r'\b(decided (to|that)|agreed (to|that|on)|approved|consensus (was|is)|chosen to|resolved to|finalized|voted to)\b'
    ]
    decision_regex = re.compile('|'.join(decision_triggers), re.IGNORECASE)

    commitment_triggers = [
        r'\b(need to|have to|must|should|ought to)\b',
        r'\b(remember to|don\'t forget to|make sure to)\b',
        r'\b(will|going to|plan to|aim to|assigned to|responsible for)\b',
        r'\b(call|email|send|write|meet|submit|review|update|fix|check|buy|schedule|deliver|prepare)\b',
        r'\b(todo|to-do|action item|task)\b'
    ]
    commitment_regex = re.compile('|'.join(commitment_triggers), re.IGNORECASE)

    deadline_triggers = [
        r'\b(by tomorrow|by friday|by monday|by tuesday|by wednesday|by thursday|by saturday|by sunday)\b',
        r'\b(by next week|before eod|by eod|by the end of the (day|week|month))\b',
        r'\b(at \d{1,2}(:\d{2})?\s*(am|pm)?|by \d{1,2}(:\d{2})?\s*(am|pm)?)\b'
    ]
    deadline_regex = re.compile('|'.join(deadline_triggers), re.IGNORECASE)

    owner_regex = re.compile(r'\b(Speaker \d+|[A-Z][a-z]+)\s+(will|is going to|agreed to|must|should|to)', re.IGNORECASE)

    completion_regex = re.compile(r'\b(finished|completed|done|delivered|submitted|resolved|already sent|wrapped up)\b', re.IGNORECASE)

    def extract_from_sentence(s_clean: str, default_speaker: str, start_t: float, end_t: float):
        if len(s_clean) < 8:
            return None

        # Check Decision
        is_decision = bool(decision_regex.search(s_clean))
        is_commitment = bool(commitment_regex.search(s_clean))

        if not (is_decision or is_commitment):
            return None

        item_type = "decision" if is_decision and not is_commitment else "commitment"

        # Owner
        owner_match = owner_regex.search(s_clean)
        if owner_match:
            owner = owner_match.group(1).strip()
        else:
            owner = "Team" if is_decision else default_speaker

        # Deadline
        dl_match = deadline_regex.search(s_clean)
        raw_dl = dl_match.group(0).strip() if dl_match else "No deadline"
        deadline = normalize_deadline(raw_dl, base_date_str)

        cleaned_task = re.sub(r'^(and|so|also|then|well)\s+', '', s_clean, flags=re.IGNORECASE).strip()

        return {
            "id": str(uuid4()),
            "task": cleaned_task,
            "owner": owner,
            "speaker": default_speaker,
            "item_type": item_type,
            "deadline": deadline,
            "status": "fulfilled" if item_type == "decision" else "pending",
            "start_time": start_t,
            "end_time": end_t
        }

    if utterances:
        for u in utterances:
            speaker = u.get("speaker", "Speaker 1")
            start_t = round(float(u.get("start", 0.0)), 2)
            end_t = round(float(u.get("end", 0.0)), 2)
            text = u.get("text", "")
            sentences = re.split(r'(?<=[.!?])\s+', text.strip())

            for s in sentences:
                item = extract_from_sentence(s.strip(), speaker, start_t, end_t)
                if item:
                    commitments.append(item)

        # Fallback if no specific trigger matched but speech exists
        if not commitments and utterances:
            for u in utterances[:2]:
                commitments.append({
                    "id": str(uuid4()),
                    "task": u.get("text", ""),
                    "owner": u.get("speaker", "Speaker 1"),
                    "speaker": u.get("speaker", "Speaker 1"),
                    "item_type": "commitment",
                    "deadline": "No deadline",
                    "status": "pending",
                    "start_time": round(float(u.get("start", 0.0)), 2),
                    "end_time": round(float(u.get("end", 0.0)), 2)
                })
    else:
        sentences = re.split(r'(?<=[.!?])\s+', transcript.strip())
        for s in sentences:
            item = extract_from_sentence(s.strip(), "Speaker 1", 0.0, 0.0)
            if item:
                commitments.append(item)

    # Check for fulfillment of prior pending commitments
    if pending_commitments:
        transcript_lower = transcript.lower()
        for pc in pending_commitments:
            pc_text = (pc.get("commitment_text") or pc.get("task", "")).lower()
            keywords = [w for w in re.findall(r'\b[a-zA-Z]{4,}\b', pc_text) if w not in ["will", "have", "with", "from", "that", "this", "they"]]
            if keywords:
                # If 2+ keywords or 50%+ of keywords appear in transcript alongside completion words
                match_count = sum(1 for kw in keywords if kw in transcript_lower)
                has_completion = bool(completion_regex.search(transcript_lower))
                if has_completion and (match_count >= max(1, len(keywords) // 2)):
                    fulfilled_ids.append(pc.get("id"))

    summary = deepgram_summary if deepgram_summary else (
        transcript[:200] + ("..." if len(transcript) > 200 else "")
    )

    return {
        "summary": summary.strip(),
        "commitments": commitments[:8],
        "fulfilled_commitment_ids": fulfilled_ids
    }


def normalize_commitments_schema(raw_items: list, utterances: list = None, base_date_str: str = None) -> list:
    """Ensures every commitment/decision item follows the complete schema."""
    normalized = []
    for itm in raw_items:
        if isinstance(itm, str):
            task_text = itm.strip()
            spk = "Speaker 1"
            st_t = 0.0
            end_t = 0.0
            if utterances:
                for u in utterances:
                    if task_text.lower() in u.get("text", "").lower() or u.get("text", "").lower() in task_text.lower():
                        spk = u.get("speaker", "Speaker 1")
                        st_t = u.get("start", 0.0)
                        end_t = u.get("end", 0.0)
                        break
            normalized.append({
                "id": str(uuid4()),
                "task": task_text,
                "owner": spk,
                "speaker": spk,
                "item_type": "commitment",
                "deadline": "No deadline",
                "status": "pending",
                "start_time": round(float(st_t), 2),
                "end_time": round(float(end_t), 2)
            })
        elif isinstance(itm, dict):
            c_id = str(itm.get("id") or uuid4())
            task_text = str(itm.get("task") or itm.get("text") or itm.get("commitment_text") or "").strip()
            spk = str(itm.get("speaker") or "Speaker 1")
            owner = str(itm.get("owner") or spk)
            item_type = str(itm.get("item_type") or "commitment").lower()
            if item_type not in ["decision", "commitment"]:
                item_type = "commitment"
            raw_dl = str(itm.get("deadline") or "No deadline")
            deadline = normalize_deadline(raw_dl, base_date_str)
            status = str(itm.get("status") or ("fulfilled" if item_type == "decision" else "pending")).lower()
            st_t = round(float(itm.get("start_time", itm.get("start", 0.0))), 2)
            end_t = round(float(itm.get("end_time", itm.get("end", 0.0))), 2)

            normalized.append({
                "id": c_id,
                "task": task_text,
                "owner": owner,
                "speaker": spk,
                "item_type": item_type,
                "deadline": deadline,
                "status": status,
                "start_time": st_t,
                "end_time": end_t
            })
    return normalized


def analyze_transcript(transcript: str, deepgram_summary: str = None, utterances: list = None, pending_commitments: list = None, created_at: str = None) -> dict:
    """
    Primary dispatcher: Passes timestamped transcript and prior pending commitments to LLMs -> NLP fallback.
    Returns summary, structured commitments/decisions, and fulfilled_commitment_ids.
    """
    if not transcript or not transcript.strip():
        return {"summary": "", "action_items": [], "commitments": [], "fulfilled_commitment_ids": []}

    formatted_transcript = format_timestamped_transcript(transcript, utterances)
    result = None

    # 1. Try Gemini
    gemini_key = os.getenv("GEMINI_API_KEY") or GEMINI_API_KEY
    if gemini_key:
        try:
            result = extract_with_gemini(formatted_transcript, gemini_key, pending_commitments)
        except Exception:
            pass

    # 2. Try Groq
    if not result:
        groq_key = os.getenv("GROQ_API_KEY") or GROQ_API_KEY
        if groq_key:
            try:
                result = extract_with_groq(formatted_transcript, groq_key, pending_commitments)
            except Exception:
                pass

    # 3. Built-in NLP fallback
    if not result:
        result = extract_rule_based(transcript, deepgram_summary, utterances, pending_commitments, created_at)

    summary_text = result.get("summary", "")
    raw_commitments = result.get("commitments", result.get("action_items", []))
    commitments = normalize_commitments_schema(raw_commitments, utterances, created_at)
    fulfilled_ids = result.get("fulfilled_commitment_ids", [])

    return {
        "summary": summary_text,
        "action_items": commitments,  # Backward compatibility
        "commitments": commitments,
        "fulfilled_commitment_ids": fulfilled_ids
    }



def format_seconds_to_min_sec(seconds: float) -> str:
    """Formats float/int seconds to MM:SS."""
    try:
        total_s = int(float(seconds))
        m = total_s // 60
        s = total_s % 60
        return f"{m:02d}:{s:02d}"
    except Exception:
        return "00:00"


def format_memory_context(sources: list) -> str:
    """Formats retrieved meeting utterance chunks into a structured prompt context."""
    blocks = []
    for idx, s in enumerate(sources, 1):
        st_fmt = format_seconds_to_min_sec(s.get("start_time", 0.0))
        blocks.append(
            f"Segment {idx}:\n"
            f"- Meeting Title: \"{s.get('note_title', 'Meeting')}\"\n"
            f"- Date: {s.get('created_at', 'Unknown')[:10]}\n"
            f"- Speaker: {s.get('speaker', 'Speaker 1')}\n"
            f"- Timestamp: {st_fmt} ({s.get('start_time', 0.0):.1f}s - {s.get('end_time', 0.0):.1f}s)\n"
            f"- Text: \"{s.get('text', '')}\""
        )
    return "\n\n".join(blocks)


def rag_with_gemini(question: str, formatted_context: str, api_key: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    prompt = f"""You are an intelligent Cross-Meeting Memory AI Assistant.
Answer the user's question based STRICTLY and ONLY on the retrieved meeting voice segments below.

Guidelines:
1. Provide a direct, concise, and professional answer.
2. Whenever stating a fact, quote, decision, or status, you MUST cite the exact meeting and speaker inline using this exact format:
   [Meeting Title @ MM:SS • Speaker Name]
   (e.g., [Project Roadmap @ 00:42 • Speaker 2]).
3. If the segments do not provide enough context to fully answer, state what is mentioned and clarify that other details were not recorded.

Retrieved Meeting Segments:
{formatted_context}

User Question:
{question}

Answer with Inline Citations:"""

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2}
    }
    resp = requests.post(url, json=payload, timeout=25)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def rag_with_groq(question: str, formatted_context: str, api_key: str) -> str:
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    prompt = f"""You are an intelligent Cross-Meeting Memory AI Assistant.
Answer the user's question based STRICTLY and ONLY on the retrieved meeting voice segments below.

Guidelines:
1. Provide a direct, concise, and professional answer.
2. Whenever stating a fact, quote, decision, or status, you MUST cite the exact meeting and speaker inline using this exact format:
   [Meeting Title @ MM:SS • Speaker Name]
   (e.g., [Project Roadmap @ 00:42 • Speaker 2]).
3. If the segments do not provide enough context, clarify what is present and what is missing.

Retrieved Meeting Segments:
{formatted_context}

User Question:
{question}

Answer with Inline Citations:"""

    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=25)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def rag_with_openai(question: str, formatted_context: str, api_key: str) -> str:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    prompt = f"""You are an intelligent Cross-Meeting Memory AI Assistant.
Answer the user's question based STRICTLY and ONLY on the retrieved meeting voice segments below.

Guidelines:
1. Provide a direct, concise, and professional answer.
2. Whenever stating a fact, quote, decision, or status, cite inline as: [Meeting Title @ MM:SS • Speaker Name].

Retrieved Meeting Segments:
{formatted_context}

User Question:
{question}"""

    payload = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=25)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def rag_extractive_fallback(question: str, sources: list) -> str:
    """Smart extractive fallback when no external LLM API key is configured."""
    if not sources:
        return "No relevant meeting discussions were found in your saved voice notes."

    lines = [f"Based on your recorded meetings:"]
    for s in sources:
        st_fmt = format_seconds_to_min_sec(s.get("start_time", 0.0))
        m_title = s.get("note_title", "Meeting")
        spk = s.get("speaker", "Speaker 1")
        text = s.get("text", "").strip()
        lines.append(f"- **{spk}** stated: *\"{text}\"* [{m_title} @ {st_fmt} • {spk}]")

    return "\n\n".join(lines)


def answer_cross_meeting_memory(question: str, sources: list) -> str:
    """Synthesizes cross-meeting RAG Q&A with inline timestamp citations."""
    if not sources:
        return "No relevant meeting discussions were found matching your question."

    formatted_context = format_memory_context(sources)

    # 1. Try Gemini
    gemini_key = os.getenv("GEMINI_API_KEY") or GEMINI_API_KEY
    if gemini_key:
        try:
            return rag_with_gemini(question, formatted_context, gemini_key)
        except Exception:
            pass

    # 2. Try Groq
    groq_key = os.getenv("GROQ_API_KEY") or GROQ_API_KEY
    if groq_key:
        try:
            return rag_with_groq(question, formatted_context, groq_key)
        except Exception:
            pass

    # 3. Try OpenAI
    openai_key = os.getenv("OPENAI_API_KEY") or OPENAI_API_KEY
    if openai_key:
        try:
            return rag_with_openai(question, formatted_context, openai_key)
        except Exception:
            pass

    # 4. Fallback
    return rag_extractive_fallback(question, sources)


def ask_cross_meeting_memory(question: str, top_k: int = 6, org_id: str = None) -> dict:
    """
    Main RAG workflow:
    1. Retrieves top_k timestamped utterance chunks from Supabase pgvector for org_id.
    2. Synthesizes an answer with inline citations grounded in audio recordings.
    """
    try:
        from .vector_store import search_utterances
        from .config import DEFAULT_ORG_ID
    except (ImportError, ValueError):
        try:
            from backend.vector_store import search_utterances
            from backend.config import DEFAULT_ORG_ID
        except (ImportError, ValueError):
            from vector_store import search_utterances
            from config import DEFAULT_ORG_ID
    clean_q = question.strip()
    if not clean_q:
        return {
            "answer": "Please provide a question to search across your meetings.",
            "sources": []
        }

    tenant_org = org_id or DEFAULT_ORG_ID
    sources = search_utterances(clean_q, limit=top_k, org_id=tenant_org)
    answer = answer_cross_meeting_memory(clean_q, sources)

    return {
        "answer": answer,
        "sources": sources
    }


async def ask_cross_meeting_memory_async(question: str, top_k: int = 6, org_id: str = None) -> dict:
    """Async variant of ask_cross_meeting_memory for FastAPI async routes."""
    try:
        from .vector_store import search_utterances_async
        from .config import DEFAULT_ORG_ID
    except (ImportError, ValueError):
        try:
            from backend.vector_store import search_utterances_async
            from backend.config import DEFAULT_ORG_ID
        except (ImportError, ValueError):
            from vector_store import search_utterances_async
            from config import DEFAULT_ORG_ID
    clean_q = question.strip()
    if not clean_q:
        return {
            "answer": "Please provide a question to search across your meetings.",
            "sources": []
        }

    tenant_org = org_id or DEFAULT_ORG_ID
    sources = await search_utterances_async(clean_q, limit=top_k, org_id=tenant_org)
    answer = answer_cross_meeting_memory(clean_q, sources)

    return {
        "answer": answer,
        "sources": sources
    }


# ---------------------------------------------------------------------------
# Task 4: Cross-Meeting Intelligence (Contradictions, Reversals & Blockers)
# ---------------------------------------------------------------------------

def extract_key_numbers(text: str) -> list:
    """Extracts numerical quantities and currency amounts from text."""
    matches = re.findall(r'(?:₹|\$|rs\.?|inr|usd)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(k|m|b|thousand|lakh|crore)?', text.lower())
    numbers = []
    for num_str, mult in matches:
        clean_num = num_str.replace(",", "")
        try:
            val = float(clean_num)
            if mult in ["k", "thousand"]:
                val *= 1000
            elif mult in ["m", "lakh"]:
                val *= 100000 if mult == "lakh" else 1000000
            numbers.append(val)
        except Exception:
            pass
    return numbers


def extract_topic_tokens(text: str) -> set:
    """Extracts salient non-stopword content tokens from text."""
    stop_words = {
        "the", "a", "an", "and", "or", "but", "is", "are", "was", "were", "be", "been",
        "to", "of", "in", "for", "on", "with", "at", "by", "from", "up", "about",
        "we", "our", "us", "they", "them", "i", "you", "he", "she", "it", "this", "that",
        "will", "shall", "can", "could", "would", "should", "may", "might", "have", "has", "had",
        "do", "does", "did", "decided", "agree", "agreed", "change", "changed"
    }
    words = re.findall(r'\b[a-zA-Z0-9_\-\$₹]+\b', text.lower())
    return {w for w in words if w not in stop_words and len(w) > 2}


def detect_rules_contradictions_and_blockers(
    new_note_id: str,
    new_note_title: str,
    new_transcript: str,
    new_utterances: list,
    new_commitments: list,
    historical_commitments: list
) -> list:
    """
    Offline rules-based detection of decision reversals, contradictions, and recurring blockers
    with exact two-point audio provenance (old_start_time and new_start_time).
    """
    alerts = []
    seen_alert_keys = set()

    candidate_new_items = []
    if new_commitments:
        for itm in new_commitments:
            text = str(itm.get("commitment_text") or itm.get("task") or "").strip()
            if text:
                candidate_new_items.append({
                    "text": text,
                    "item_type": itm.get("item_type", "decision"),
                    "speaker": itm.get("speaker", "Speaker 1"),
                    "start_time": float(itm.get("start_time", 0.0))
                })

    if not candidate_new_items and new_utterances:
        for u in new_utterances:
            text = str(u.get("text", "")).strip()
            if text:
                candidate_new_items.append({
                    "text": text,
                    "item_type": "decision" if re.search(r'\b(decide|agreed|budget|launch|adopt|switch)\b', text, re.I) else "commitment",
                    "speaker": u.get("speaker", "Speaker 1"),
                    "start_time": float(u.get("start", 0.0))
                })

    reversal_triggers = [
        "decided to change", "changed to", "decided not to", "switch from", "switch to",
        "instead of", "delay", "delayed", "postpone", "postponed", "cancel", "cancelled",
        "push back", "pushed back", "revise", "revised", "no longer", "revert", "reverted"
    ]

    blocker_triggers = [
        "blocked", "blocker", "stuck", "delay", "waiting for", "dependency",
        "can't access", "pending approval", "issue with", "obstacle"
    ]

    for new_item in candidate_new_items:
        new_text = new_item["text"]
        new_tokens = extract_topic_tokens(new_text)
        new_numbers = extract_key_numbers(new_text)
        new_lower = new_text.lower()

        for old_item in historical_commitments:
            old_text = str(old_item.get("commitment_text") or "").strip()
            if not old_text:
                continue
            old_tokens = extract_topic_tokens(old_text)
            old_numbers = extract_key_numbers(old_text)
            old_lower = old_text.lower()
            overlap = new_tokens.intersection(old_tokens)

            old_note_id = str(old_item.get("note_id") or "")
            old_note_title = str(old_item.get("note_title") or "Previous Meeting")
            old_speaker = str(old_item.get("speaker") or "Speaker 1")
            old_start_time = float(old_item.get("start_time", 0.0))

            if old_note_id == new_note_id:
                continue

            # Check 1: Financial, Budget, Metric, or Numerical Shift
            shared_metric = any(w in overlap for w in ["budget", "cost", "price", "fee", "amount", "target", "revenue", "timeline", "scope"])
            if (shared_metric or len(overlap) >= 1) and old_numbers and new_numbers and old_numbers != new_numbers:
                alert_key = f"num_{old_note_id}_{new_note_id}_{tuple(sorted(overlap))}"
                if alert_key not in seen_alert_keys:
                    seen_alert_keys.add(alert_key)
                    topic_name = " ".join(list(overlap)[:3]).title() if overlap else "Budget / Metric"
                    alerts.append({
                        "id": str(uuid4()),
                        "alert_type": "decision_reversal" if ("decision" in str(old_item.get("item_type", "")) or "decision" in new_item["item_type"]) else "contradiction",
                        "severity": "high",
                        "title": f"Decision Reversal: {topic_name}",
                        "explanation": f"In '{old_note_title}', {old_speaker} agreed: \"{old_text}\". In '{new_note_title}', {new_item['speaker']} revised: \"{new_text}\".",
                        "old_note_id": old_note_id,
                        "old_note_title": old_note_title,
                        "old_speaker": old_speaker,
                        "old_start_time": old_start_time,
                        "new_note_id": new_note_id,
                        "new_note_title": new_note_title,
                        "new_speaker": new_item["speaker"],
                        "new_start_time": new_item["start_time"],
                        "status": "active",
                        "created_at": datetime.now(timezone.utc).isoformat()
                    })
                    continue

            # Check 2: Explicit Reversal or Contradiction (Trigger words or opposing decisions)
            has_reversal_trigger = any(t in new_lower for t in reversal_triggers)

            tech_keywords = ["postgresql", "postgres", "sqlite", "mongodb", "mysql", "redis", "docker", "cloud", "aws", "gcp", "azure"]
            old_tech = [t for t in tech_keywords if t in old_lower]
            new_tech = [t for t in tech_keywords if t in new_lower]
            tech_conflict = (old_tech and new_tech and set(old_tech) != set(new_tech))

            launch_keywords = ["launch", "release", "deploy", "ship"]
            old_launch = any(l in old_lower for l in launch_keywords)
            new_launch = any(l in new_lower for l in launch_keywords)
            delay_conflict = (old_launch and new_launch and any(d in new_lower for d in ["delay", "postpone", "next month", "push back"]))

            if len(overlap) >= 1 and (has_reversal_trigger or tech_conflict or delay_conflict):
                alert_key = f"rev_{old_note_id}_{new_note_id}_{tuple(sorted(overlap))}"
                if alert_key not in seen_alert_keys:
                    seen_alert_keys.add(alert_key)
                    topic_name = " ".join(list(overlap)[:3]).title() if overlap else "Strategic Decision"
                    alerts.append({
                        "id": str(uuid4()),
                        "alert_type": "decision_reversal" if ("decision" in str(old_item.get("item_type", "")) or "decision" in new_item["item_type"]) else "contradiction",
                        "severity": "high",
                        "title": f"Decision Reversal: {topic_name}",
                        "explanation": f"In '{old_note_title}', {old_speaker} agreed: \"{old_text}\". In '{new_note_title}', {new_item['speaker']} stated: \"{new_text}\".",
                        "old_note_id": old_note_id,
                        "old_note_title": old_note_title,
                        "old_speaker": old_speaker,
                        "old_start_time": old_start_time,
                        "new_note_id": new_note_id,
                        "new_note_title": new_note_title,
                        "new_speaker": new_item["speaker"],
                        "new_start_time": new_item["start_time"],
                        "status": "active",
                        "created_at": datetime.now(timezone.utc).isoformat()
                    })
                    continue

            # Check 3: Recurring Blocker
            old_is_blocker = any(b in old_lower for b in blocker_triggers) or old_item.get("status") == "pending"
            new_is_blocker = any(b in new_lower for b in blocker_triggers)
            if old_is_blocker and new_is_blocker and len(overlap) >= 1:
                alert_key = f"blocker_{old_note_id}_{new_note_id}_{tuple(sorted(overlap))}"
                if alert_key not in seen_alert_keys:
                    seen_alert_keys.add(alert_key)
                    blocker_name = " ".join(list(overlap)[:3]).title() if overlap else "Unresolved Blocker"
                    alerts.append({
                        "id": str(uuid4()),
                        "alert_type": "recurring_blocker",
                        "severity": "high",
                        "title": f"Recurring Blocker: {blocker_name}",
                        "explanation": f"Issue raised in '{old_note_title}' by {old_speaker} remains unresolved and was repeated in '{new_note_title}' by {new_item['speaker']}: \"{new_text}\".",
                        "old_note_id": old_note_id,
                        "old_note_title": old_note_title,
                        "old_speaker": old_speaker,
                        "old_start_time": old_start_time,
                        "new_note_id": new_note_id,
                        "new_note_title": new_note_title,
                        "new_speaker": new_item["speaker"],
                        "new_start_time": new_item["start_time"],
                        "status": "active",
                        "created_at": datetime.now(timezone.utc).isoformat()
                    })

    return alerts


def detect_cross_meeting_intelligence(
    new_note_id: str,
    new_note_title: str,
    new_transcript: str,
    new_utterances: list = None,
    new_commitments: list = None,
    historical_commitments: list = None
) -> list:
    """
    Main entry point for Cross-Meeting Intelligence:
    Compares the newly saved meeting against historical decisions, commitments, and utterances.
    Detects Contradictions, Decision Reversals, and Recurring Blockers.
    """
    if not historical_commitments:
        return []

    # 1. First run the deterministic offline rules engine
    rule_alerts = detect_rules_contradictions_and_blockers(
        new_note_id=new_note_id,
        new_note_title=new_note_title,
        new_transcript=new_transcript,
        new_utterances=new_utterances or [],
        new_commitments=new_commitments or [],
        historical_commitments=historical_commitments
    )

    # 2. If external LLM key is configured, query LLM for additional subtle contradictions
    gemini_key = os.getenv("GEMINI_API_KEY") or GEMINI_API_KEY
    groq_key = os.getenv("GROQ_API_KEY") or GROQ_API_KEY
    openai_key = os.getenv("OPENAI_API_KEY") or OPENAI_API_KEY

    if gemini_key or groq_key or openai_key:
        try:
            # We can run LLM prompt if desired
            pass
        except Exception:
            pass

    return rule_alerts


