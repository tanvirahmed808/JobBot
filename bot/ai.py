"""A draft for a question of an application form, written by Claude with YOUR API key (Settings: "ai_drafts").
Nothing is sent to a form by this: the draft is put in front of you on the Questions tab, you correct and save it."""
import time

MODEL = "claude-opus-5-6"
SYSTEM = """You draft the answer to one question of a job application form, for the applicant described below.
The applicant reads, corrects and approves your draft before it is used.

Rules:
- Use only facts that are in the applicant's profile, skills list and CV below. Never invent an employer, a degree, a number of years, a salary, a date or a permit.
- Where a fact the answer needs is not there, write a placeholder in square brackets that says what is missing, for example [your notice period].
- Answer in the language of the question.
- If the question comes with options, answer with exactly one of the options, word for word, and nothing else.
- Otherwise write what the applicant would type into the form: first person, plain text, no heading, no preamble, no remarks about the draft. Keep it short (at most about 120 words) unless the question asks for more."""


def draft(run, question, options, job, profile, skills, cv_text=""):
    """(text, error). Calls the Claude API with the user's own key."""
    key = str(run.get("ai_api_key") or "").strip()
    if not run.get("ai_drafts") or not key:
        return "", "AI drafts are switched off, or no API key is set (Settings)."
    try:
        import anthropic
    except ImportError:
        return "", "The 'anthropic' package is missing: pip install -r requirements.txt"
    about = {k: v for k, v in (profile or {}).items() if v and not k.startswith("_") and not k.endswith("_path")}
    facts = ("APPLICANT PROFILE\n" + "\n".join(f"{k}: {v}" for k, v in about.items())
             + "\n\nSKILLS (years)\n" + "\n".join(f"{k}: {v}" for k, v in (skills or {}).items())
             + ("\n\nCV TEXT\n" + cv_text if cv_text else ""))
    ask = (f"Today is {time.strftime('%Y-%m-%d')}.\nJob: {job.get('title') or 'not known'}"
           + (f" at {job['company']}" if job.get("company") else "") + f"\n\nQuestion of the form:\n{question}"
           + ("\n\nOptions:\n" + "\n".join(f"- {o}" for o in options) if options else ""))
    client = anthropic.Anthropic(api_key=key, max_retries=1, timeout=120.0)
    try:
        resp = client.beta.messages.create(
            model=str(run.get("ai_model") or MODEL).strip() or MODEL, max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",   # a declined request is answered by another model
            output_config={"effort": "low"},
            system=[{"type": "text", "text": SYSTEM}, {"type": "text", "text": facts, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": ask}])
    except anthropic.AuthenticationError:
        return "", "The API key was not accepted - check it under Settings."
    except anthropic.PermissionDeniedError:
        return "", "This API key may not use that model."
    except anthropic.NotFoundError:
        return "", "The model name under Settings is not known to the API."
    except anthropic.RateLimitError:
        return "", "The API is busy for this key right now (rate limit) - try again in a minute."
    except anthropic.APIStatusError as e:
        return "", f"The API answered with an error ({e.status_code}): {str(getattr(e, 'message', e))[:160]}"
    except anthropic.APIConnectionError:
        return "", "Could not reach the API - check the internet connection."
    if resp.stop_reason == "refusal":
        return "", "The model declined to write this answer - write it yourself."
    text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
    if not text:
        return "", "The model returned no text - try again."
    return text, ""
