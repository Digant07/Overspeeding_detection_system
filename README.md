## Overspeed Detection & E-Challan System

This project is a demo full-stack system that:

- Detects overspeeding vehicles from CCTV/video feed
- Extracts number plates using ANPR
- Looks up vehicle owner details from a SQLite database
- Generates an E-Challan PDF
- Sends a structured HTML email with proof image, video clip, and challan PDF
- Exposes a React + Tailwind dashboard to view and filter violations

### Tech Stack

- **Backend**: FastAPI, OpenCV, YOLOv8 (via `ultralytics`), DeepSORT, EasyOCR/Tesseract, SQLite, ReportLab, SMTP
- **Frontend**: React, Vite, Tailwind CSS

### Project Structure

```text
overspeed-detection/
  backend/
    main.py
    speed_detection.py
    anpr.py
    challan_generator.py
    email_service.py
    database.py
    models/
    uploads/
    generated_challans/
    requirements.txt
  frontend/
    src/
    components/
    package.json
  .env.example
```

See `backend/README` sections and inline comments for how to configure models and SMTP for your environment.

### To Run backend :
cd "C:\Users\digan\Coding files\SCP\overspeed-detection\backend"

.\.venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt

python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000

### To Run frontend
cd "C:\Users\digan\Coding files\SCP\overspeed-detection\frontend"

npm install 

npm run dev

### To Run Speed Detection 
cd "C:\Users\digan\Coding files\SCP\overspeed-detection\backend"

.\.venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt

python speed_detection.py

