import os
import re
import json
import sqlite3
from io import BytesIO
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from flask import Flask, render_template, request, jsonify
from werkzeug.utils import secure_filename
from pypdf import PdfReader
from docx import Document

load_dotenv()

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB uploads
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "trusthire.db")
ALLOWED_EXTENSIONS = {"txt", "pdf", "docx"}

# Optional OpenAI-compatible API configuration.
# The app remains functional without an API key using its transparent rule engine.
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_API_URL = os.getenv("AI_API_URL", "https://api.openai.com/v1/chat/completions").strip()
AI_MODEL = os.getenv("AI_MODEL", "gpt-4o-mini").strip()


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                company TEXT DEFAULT '',
                description TEXT NOT NULL,
                risk_score INTEGER NOT NULL,
                risk_level TEXT NOT NULL,
                indicators_json TEXT NOT NULL,
                explanation TEXT NOT NULL,
                recommendation TEXT NOT NULL,
                saved INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scam_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company TEXT DEFAULT '',
                contact TEXT DEFAULT '',
                details TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


RULES = [
    (["registration fee", "application fee", "processing fee", "security deposit",
      "pay to apply", "upfront payment", "training fee", "joining fee"],
     28, "The listing asks for an upfront payment or fee.", "high"),
    (["otp", "upi pin", "password", "bank account details", "card number",
      "send your aadhaar", "aadhaar card", "pan card copy"],
     25, "The listing requests sensitive identity, banking, or account information.", "high"),
    (["earn ₹5000 daily", "earn 5000 daily", "₹10000 per day", "10000 per day",
      "guaranteed income", "double your money", "easy money"],
     18, "The listing makes unusually high or guaranteed income claims.", "medium"),
    (["no interview", "without interview", "selected without interview",
      "direct selection", "guaranteed job", "100% job guarantee"],
     16, "The listing promises selection or a job without a credible process.", "medium"),
    (["limited vacancies", "apply immediately", "hurry up", "offer expires today",
      "last chance", "act now"],
     9, "Urgent language may be pressuring applicants to act before checking details.", "medium"),
    (["whatsapp only", "telegram only", "contact on whatsapp",
      "message on telegram"],
     8, "The recruiter appears to rely on informal messaging channels.", "medium"),
    (["no skills required", "no experience required", "work 1 hour earn",
      "earn from home instantly"],
     8, "The listing advertises unusually easy work or entry requirements.", "low"),
    (["pay for laptop", "courier fee", "document verification fee"],
     22, "The listing may require payment for equipment, delivery, or verification.", "high"),
]


def analyze_text(title, description, company=""):
    combined = f"{title}\n{company}\n{description}".lower()
    score = 0
    indicators = []
    for keywords, weight, message, severity in RULES:
        matched = [word for word in keywords if word in combined]
        if matched:
            score += weight
            indicators.append({
                "message": message,
                "severity": severity,
                "evidence": matched[:3]
            })

    # Flag suspicious contact patterns without treating a personal email alone as proof.
    email_matches = re.findall(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", combined)
    public_domains = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "rediffmail.com"}
    if any(email.split("@")[-1].lower() in public_domains for email in email_matches):
        indicators.append({
            "message": "A personal email provider appears in the listing. Verify that the recruiter is authorized.",
            "severity": "low",
            "evidence": ["personal email domain"]
        })
        score += 4

    score = min(score, 100)
    if score >= 60:
        level = "High Risk"
        recommendation = "Do not pay or share sensitive information. Verify the employer using independently found official contact details."
    elif score >= 30:
        level = "Suspicious"
        recommendation = "Pause before applying. Confirm the role, recruiter, domain, and hiring process through the company's official channels."
    else:
        level = "Low Risk"
        recommendation = "No strong predefined warning pattern was detected. This is not proof of legitimacy; independently verify the employer and offer."

    if not indicators:
        indicators.append({
            "message": "No predefined scam indicators were matched in the submitted text.",
            "severity": "low",
            "evidence": []
        })

    explanation = (
        f"TrustHire matched {len(indicators)} warning signal(s). "
        "The score is a preliminary screening result based on text patterns and should not be treated as a factual verdict."
    )
    return {
        "risk_score": score,
        "risk_level": level,
        "indicators": indicators,
        "explanation": explanation,
        "recommendation": recommendation
    }


def optional_ai_review(title, company, description, result):
    """Add an AI explanation only when an OpenAI-compatible API key is configured."""
    if not AI_API_KEY:
        result["ai_status"] = "not_configured"
        result["ai_explanation"] = (
            "AI provider not configured. The displayed result uses TrustHire's local rule-based screening."
        )
        return result

    prompt = (
        "You are a cautious job-scam risk assistant. Review the job listing below. "
        "Do not claim a company is verified or fraudulent without evidence. "
        "Explain concrete warning signs, what cannot be confirmed from text alone, "
        "and practical verification steps. Keep the answer under 130 words.\n\n"
        f"Title: {title}\nCompany: {company}\nDescription: {description[:7000]}\n"
        f"Rule-based score: {result['risk_score']}/100 ({result['risk_level']})\n"
        f"Matched indicators: {json.dumps(result['indicators'], ensure_ascii=False)}"
    )
    try:
        response = requests.post(
            AI_API_URL,
            headers={"Authorization": f"Bearer {AI_API_KEY}", "Content-Type": "application/json"},
            json={
                "model": AI_MODEL,
                "messages": [
                    {"role": "system", "content": "Be precise, cautious, and evidence-based."},
                    {"role": "user", "content": prompt}
                ],
                "temperature": 0.2,
                "max_tokens": 220
            },
            timeout=25
        )
        response.raise_for_status()
        payload = response.json()
        content = payload["choices"][0]["message"]["content"].strip()
        result["ai_status"] = "available"
        result["ai_explanation"] = content
    except Exception:
        app.logger.exception("Optional AI provider request failed")
        result["ai_status"] = "unavailable"
        result["ai_explanation"] = (
            "The AI service could not be reached. The local rule-based result is still available."
        )
    return result


def save_analysis(title, company, description, result):
    with get_db() as conn:
        cursor = conn.execute("""
            INSERT INTO analyses
            (title, company, description, risk_score, risk_level, indicators_json,
             explanation, recommendation, saved, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """, (
            title, company, description, result["risk_score"], result["risk_level"],
            json.dumps(result["indicators"]), result["explanation"],
            result["recommendation"], now_iso()
        ))
        conn.commit()
        return cursor.lastrowid


def row_to_dict(row):
    item = dict(row)
    item["indicators"] = json.loads(item.pop("indicators_json"))
    item["saved"] = bool(item["saved"])
    item["created_at"] = item["created_at"].replace("T", " ")[:19]
    return item


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/health")
def health():
    return jsonify({"success": True, "status": "healthy", "message": "TrustHire backend is running."})


@app.route("/api/analyze", methods=["POST"])
def analyze():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form.to_dict()

    title = str(data.get("title") or data.get("opportunity_title") or "").strip()[:180]
    company = str(data.get("company") or data.get("company_name") or "").strip()[:180]
    description = str(
        data.get("description") or data.get("job_description") or
        data.get("jobDescription") or data.get("opportunity") or ""
    ).strip()

    if len(description) < 20:
        return jsonify({
            "success": False,
            "error": "Please enter a job or internship description containing at least 20 characters."
        }), 400

    result = analyze_text(title, description, company)
    result = optional_ai_review(title, company, description, result)
    analysis_id = save_analysis(title, company, description, result)
    result.update({"success": True, "id": analysis_id})
    return jsonify(result)


def normalize_domain(value):
    value = (value or "").strip().lower()
    if not value:
        return ""
    if "@" in value and "://" not in value:
        return value.rsplit("@", 1)[-1].strip()
    if not value.startswith(("http://", "https://")):
        value = "https://" + value
    try:
        return (urlparse(value).hostname or "").lower().removeprefix("www.")
    except Exception:
        return ""


@app.route("/api/company-check", methods=["POST"])
def company_check():
    data = request.get_json(silent=True) or {}
    company = str(data.get("company") or "").strip()
    website = str(data.get("website") or "").strip()
    email = str(data.get("email") or "").strip()
    recruiter = str(data.get("recruiter") or "").strip()

    if not company:
        return jsonify({"success": False, "error": "Enter the company name to continue."}), 400

    checks = []
    score = 50
    website_domain = normalize_domain(website)
    email_domain = normalize_domain(email)
    free_domains = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "rediffmail.com"}

    if website:
        if website.lower().startswith("https://"):
            checks.append({"label": "Website uses HTTPS", "status": "positive", "detail": "The supplied URL uses HTTPS. This encrypts the connection but does not prove the company is genuine."})
            score += 10
        else:
            checks.append({"label": "Website security", "status": "warning", "detail": "The supplied website does not show an HTTPS URL. Check the exact official domain."})
            score -= 8
        if website_domain:
            checks.append({"label": "Website domain provided", "status": "neutral", "detail": f"Domain supplied: {website_domain}. TrustHire has not independently verified ownership."})
    else:
        checks.append({"label": "Company website", "status": "warning", "detail": "No website was supplied, so the company's official domain cannot be compared."})
        score -= 10

    if email:
        if email_domain in free_domains:
            checks.append({"label": "Recruiter email", "status": "warning", "detail": "A public email provider is used. Ask for confirmation from an official company-domain address."})
            score -= 12
        elif website_domain and email_domain == website_domain:
            checks.append({"label": "Email and website domains match", "status": "positive", "detail": "The supplied email domain matches the supplied website domain. This is a consistency signal, not proof of authorization."})
            score += 15
        elif website_domain:
            checks.append({"label": "Email and website domains differ", "status": "warning", "detail": f"Email domain ({email_domain}) differs from website domain ({website_domain}). Confirm the relationship independently."})
            score -= 12
        else:
            checks.append({"label": "Recruiter email supplied", "status": "neutral", "detail": f"Email domain supplied: {email_domain}. Its ownership has not been verified."})
    else:
        checks.append({"label": "Recruiter email", "status": "neutral", "detail": "No recruiter email supplied."})

    if recruiter:
        checks.append({"label": "Recruiter details", "status": "neutral", "detail": "Recruiter name supplied. Identity and employment status have not been independently verified."})

    score = max(0, min(100, score))
    if score >= 70:
        label = "More Consistent Details"
    elif score >= 40:
        label = "Needs Verification"
    else:
        label = "Multiple Warning Signals"

    return jsonify({
        "success": True,
        "company": company,
        "score": score,
        "label": label,
        "checks": checks,
        "disclaimer": "This is a consistency check of the details you entered, not a live company registry, domain ownership, or background verification."
    })


def extract_offer_text(file_storage):
    filename = secure_filename(file_storage.filename or "")
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("Upload a TXT, PDF, or DOCX file.")
    raw = file_storage.read()
    if not raw:
        raise ValueError("The uploaded file is empty.")
    if extension == "txt":
        return raw.decode("utf-8", errors="ignore")
    if extension == "pdf":
        reader = PdfReader(BytesIO(raw))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    document = Document(BytesIO(raw))
    return "\n".join(paragraph.text for paragraph in document.paragraphs)


@app.route("/api/offer-analyze", methods=["POST"])
def offer_analyze():
    uploaded = request.files.get("offer_file")
    if not uploaded or not uploaded.filename:
        return jsonify({"success": False, "error": "Choose an offer letter file first."}), 400
    try:
        text = extract_offer_text(uploaded)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400

    if len(text.strip()) < 30:
        return jsonify({"success": False, "error": "Not enough readable text was found. Try a text-based PDF, DOCX, or TXT file."}), 400

    result = analyze_text("Offer Letter Review", text[:12000])
    clauses = []
    clause_patterns = [
        (r"registration fee|application fee|processing fee|security deposit|joining fee|training fee", "Payment or fee demand"),
        (r"otp|upi pin|password|bank account details|card number", "Sensitive financial or account information"),
        (r"resign|bond|penalty|liquidated damages|pay.*back", "Bond, penalty, or repayment clause"),
        (r"immediate joining|within 24 hours|urgent acceptance|sign.*today", "Unusually urgent acceptance request"),
        (r"salary.*cash|unpaid|no stipend|stipend.*later", "Unclear or unusual compensation wording"),
        (r"original documents|submit.*original", "Request to submit original documents"),
    ]
    lower = text.lower()
    for pattern, label in clause_patterns:
        if re.search(pattern, lower):
            clauses.append(label)
    if not clauses:
        clauses.append("No predefined high-concern clause was matched in the extracted text.")

    return jsonify({
        "success": True,
        "filename": secure_filename(uploaded.filename),
        "risk_score": result["risk_score"],
        "risk_level": result["risk_level"],
        "indicators": result["indicators"],
        "clauses": clauses,
        "recommendation": result["recommendation"],
        "disclaimer": "Automated text screening only. It does not determine whether the offer letter is legally valid or genuine."
    })


@app.route("/api/dashboard")
def dashboard():
    with get_db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM analyses").fetchone()[0]
        high = conn.execute("SELECT COUNT(*) FROM analyses WHERE risk_level='High Risk'").fetchone()[0]
        saved = conn.execute("SELECT COUNT(*) FROM analyses WHERE saved=1").fetchone()[0]
        reports = conn.execute("SELECT COUNT(*) FROM scam_reports").fetchone()[0]
        rows = conn.execute("SELECT * FROM analyses ORDER BY id DESC LIMIT 8").fetchall()
    return jsonify({
        "success": True,
        "stats": {"total": total, "high_risk": high, "saved": saved, "reports": reports},
        "recent": [row_to_dict(row) for row in rows]
    })


@app.route("/api/history")
def history():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM analyses ORDER BY id DESC LIMIT 100").fetchall()
    return jsonify({"success": True, "items": [row_to_dict(row) for row in rows]})


@app.route("/api/analyses/<int:analysis_id>/save", methods=["POST"])
def toggle_saved(analysis_id):
    with get_db() as conn:
        row = conn.execute("SELECT saved FROM analyses WHERE id=?", (analysis_id,)).fetchone()
        if row is None:
            return jsonify({"success": False, "error": "Analysis not found."}), 404
        new_value = 0 if row["saved"] else 1
        conn.execute("UPDATE analyses SET saved=? WHERE id=?", (new_value, analysis_id))
        conn.commit()
    return jsonify({"success": True, "saved": bool(new_value)})


@app.route("/api/saved")
def saved_analyses():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM analyses WHERE saved=1 ORDER BY id DESC").fetchall()
    return jsonify({"success": True, "items": [row_to_dict(row) for row in rows]})


@app.route("/api/report", methods=["POST"])
def report_scam():
    data = request.get_json(silent=True) or {}
    company = str(data.get("company") or "").strip()[:180]
    contact = str(data.get("contact") or "").strip()[:180]
    details = str(data.get("details") or "").strip()
    if len(details) < 20:
        return jsonify({"success": False, "error": "Please provide at least 20 characters describing the suspicious activity."}), 400
    with get_db() as conn:
        conn.execute(
            "INSERT INTO scam_reports (company, contact, details, created_at) VALUES (?, ?, ?, ?)",
            (company, contact, details, now_iso())
        )
        conn.commit()
    return jsonify({"success": True, "message": "Your report has been saved locally for review."})


@app.errorhandler(413)
def too_large(_error):
    return jsonify({"success": False, "error": "File is too large. Maximum upload size is 5 MB."}), 413


@app.errorhandler(404)
def not_found(_error):
    if request.path.startswith("/api/"):
        return jsonify({"success": False, "error": "API endpoint not found."}), 404
    return "Page not found", 404


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
