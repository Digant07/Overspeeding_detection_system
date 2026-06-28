# Overspeed Detection & E‑Challan System

A demo full‑stack system that detects overspeeding vehicles from CCTV or video feeds, performs ANPR (automatic number plate recognition), looks up owner details, generates E‑Challan PDFs, and emails violation proofs — all surfaced via a simple React + Tailwind dashboard.

Key features

- Detects overspeeding vehicles using YOLOv8 (ultralytics) + DeepSORT tracking
- Extracts number plates using EasyOCR / Tesseract (ANPR)
- Looks up vehicle owner details from a local SQLite database
- Generates E‑Challan PDF receipts using ReportLab
- Sends structured HTML email with proof image, short video clip, and challan PDF via SMTP
- Web dashboard (React + Vite + Tailwind) to view, filter, and export violations

Tech stack

- Backend: FastAPI, Python, OpenCV, ultralytics (YOLOv8), DeepSORT, EasyOCR/Tesseract, SQLite, ReportLab, SMTP
- Frontend: React, Vite, Tailwind CSS

Repository layout

```text
overspeed-detection/
  backend/
    main.py                # FastAPI app and endpoints
    speed_detection.py     # Video processing & speed estimation pipeline
    anpr.py                # Number plate detection and OCR
    challan_generator.py   # PDF generation for challans
    email_service.py       # SMTP email templates + sending
    database.py            # SQLite helpers and models
    models/                # Pretrained model weights (not committed)
    uploads/               # Saved evidence images and clips
    generated_challans/    # Generated challan PDFs
    requirements.txt
  frontend/
    src/
    components/
    package.json
  .env.example
  README.md
```

Before you begin

- This project is a demo and intended for learning and prototyping only. Do NOT use it for any production or legal enforcement workflows without proper validation, testing, and legal review.
- You will need model weights (YOLO/ANPR) and Tesseract/EasyOCR data installed locally.

Prerequisites

- Python 3.10+ (tested with 3.10/3.11)
- Node.js 16+ / npm or yarn for the frontend
- Tesseract OCR installed on your system if using Tesseract backend (optional for EasyOCR)
- (Optional) A virtual environment tool: venv, virtualenv, or conda

Configuration

1. Copy `.env.example` to `.env` and update the values:
   - SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD — credentials for sending emails
   - DATABASE_PATH — path to the SQLite database file
   - MODEL paths — point to YOLO / ANPR weights on your machine
   - OTHER settings (thresholds, speed limits) as detailed in `backend/README` or inline comments

2. Place model weights in `backend/models/` (do NOT commit large model files to the repo). Update paths in the configuration or environment variables.

Backend: install & run

Windows PowerShell (example)

cd "C:\Users\<you>\path\to\overspeed-detection\backend"

python -m venv .venv
. .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# Start the FastAPI backend
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000

The backend exposes REST endpoints (see `main.py`) for uploading videos/images, listing violations, and serving generated challans.

Frontend: install & run

cd "C:\Users\<you>\path\to\overspeed-detection\frontend"

npm install
npm run dev

Open the URL printed by Vite (usually http://localhost:5173) to view the dashboard.

Run the speed detection pipeline locally

The `speed_detection.py` script runs video processing in a standalone mode (useful for development and testing with recorded footage):

cd backend
. .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python speed_detection.py --video path/to/test_video.mp4

(Adjust CLI args in `speed_detection.py` as needed; see inline script comments for options such as video source, output directories, and speed threshold.)

Database

- A SQLite DB (default: `violations.db` or as set in `.env`) stores detected violations and owner lookups.
- You can initialize or seed the DB using the helper functions in `backend/database.py`.

Development notes

- Model files: The code expects pre-trained weights for detection (YOLO) and ANPR models to be placed in `backend/models/`. Download appropriate weights from their official sources and update path config.
- OCR: EasyOCR works out of the box for many languages. For Tesseract, install system binaries and point the wrapper to the executable if needed.
- Video/Camera: For live camera feeds, modify `speed_detection.py` to use camera index or RTSP/HTTP stream URL.
- Email: Use a transactional SMTP server or a test provider (Mailtrap) while developing to avoid accidental emails.

Testing

- Unit tests: Add tests under `backend/tests/` and `frontend/__tests__/` as needed.
- Manual testing: Run `speed_detection.py` on sample videos to verify detection, ANPR, DB writes, PDF generation, and email sending.

Security & privacy

- This system processes personally identifiable information (license plates). Handle any captured data in accordance with local laws and privacy best practices.
- Do NOT deploy the demo with real email credentials or on open networks without proper safeguards.

Contributing

Contributions are welcome. To contribute:

1. Fork the repository
2. Create a topic branch (feature/bugfix)
3. Make changes and add tests where applicable
4. Open a pull request with a clear description of your changes

License

This repo does not include a license file by default. Add a license (for example, MIT) if you want to make reuse explicit.

Acknowledgements

- YOLO (ultralytics) and DeepSORT for detection and tracking
- EasyOCR and Tesseract for OCR
- ReportLab for PDF generation

Contact

For questions, contact the repository owner: https://github.com/Digant07
