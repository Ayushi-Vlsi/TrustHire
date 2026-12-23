TRUSTHIRE - COMPLETE FLASK PROJECT

1. Keep a backup copy of your existing TrustHire folder.
2. Copy these files into your EXISTING TrustHire folder:
   app.py
   requirements.txt
   .env.example
   templates/index.html
   static/style.css
   static/script.js
3. Open a terminal in the TrustHire folder.
4. Install packages:
   py -m pip install -r requirements.txt
   (If `py` does not work, use `python -m pip install -r requirements.txt`.)
5. Start the app:
   py app.py
6. Open:
   http://127.0.0.1:5000/

The app creates trusthire.db automatically in the project folder.
It includes:
- Job/internship text screening and risk indicators
- Company detail consistency checks
- PDF, DOCX and TXT offer-letter screening
- SQLite analysis history and saved analyses
- Local scam report submission
- Dashboard counts and recent activity

OPTIONAL AI EXPLANATIONS:
The local rule-based analysis works without an API key.
For genuine AI-generated explanations, configure an OpenAI-compatible Chat Completions provider:
- Copy .env.example to .env
- Set AI_API_KEY, AI_API_URL and AI_MODEL according to your provider
- Restart Flask
Never put the API key in script.js, index.html, or a public repository.

LIMITATIONS:
- Company check is a user-entered detail consistency check, not live registry or domain ownership verification.
- Offer letter scanning requires selectable/extractable text. Image-only scanned PDFs need OCR, which is not included.
- Scam reports are stored locally and are not automatically published or sent to authorities.
- Risk scores are screening signals, not proof that a job is safe or fraudulent.
