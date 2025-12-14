# FHIR Practitioner App - Vital Signs Manager

A SMART on FHIR application for viewing and recording patient vital signs, built with FastAPI and vanilla JavaScript.

## Features

- **SMART on FHIR Launch Support**: 
  - **Standalone Launch**: Launch directly from the app with patient selection
  - **EHR Launch**: Launch from within an EHR with patient context
- **Dynamic Discovery**: Automatically discovers authorization endpoints via `.well-known/smart-configuration`
- **Patient Banner**: Displays patient demographics based on EHR token context (`need_patient_banner`)
- **Vital Signs List**: Paginated list of all patient vital signs
- **Vital Sign Details**: Click any vital to view detailed information including LOINC codes
- **Create New Vitals**: Record new vital signs with support for:
  - Heart Rate (bpm)
  - Temperature (°F)
  - Blood Pressure (systolic/diastolic as compound observation)
  - Respiratory Rate (breaths/min)
  - Oxygen Saturation (%)

## Technology Stack

- **Backend**: Python FastAPI
- **Frontend**: Vanilla HTML/CSS/JavaScript
- **Authentication**: OAuth2 with PKCE (SMART on FHIR)
- **FHIR Version**: R4

## Prerequisites

- Python 3.9+ (tested with Python 3.13.3)
- Cerner SMART on FHIR sandbox account
- Registered SMART on FHIR application

## Configuration

The application loads configuration from `config.json`. Copy `config.example.json` to `config.json` and update the values:

```json
{
    "client_id": "YOUR_CLIENT_ID_HERE",
    "fhir_base_url": "https://fhir-ehr-code.cerner.com/r4/YOUR_TENANT_ID",
    "redirect_uri": "http://127.0.0.1:8000/callback",
    "standalone_scopes": "openid fhirUser user/Patient.read user/Observation.read user/Observation.write",
    "ehr_launch_scopes": "openid fhirUser launch user/Patient.read user/Observation.read user/Observation.write",
    "app_host": "127.0.0.1",
    "app_port": 8000
}
```

**Important**: The app uses dynamic discovery via `.well-known/smart-configuration` to find authorization endpoints, so you don't need to hardcode them.

**Scope Configuration**:
- `standalone_scopes`: Used when launching directly from the app (NO `launch` scope)
- `ehr_launch_scopes`: Used when launched from within an EHR (includes `launch` scope)

The included `config.json` is pre-configured with Cerner sandbox settings.

## Installation

1. Clone or download the project files

2. Create a virtual environment:
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

   **For Python 3.13 on Windows**, if you encounter build errors, use:
   ```bash
   pip install --only-binary :all: fastapi uvicorn httpx pydantic python-multipart
   ```

4. Configure the application:
   - Copy `config.example.json` to `config.json` (if not already present)
   - Update the values with your Cerner sandbox credentials

5. Run the application:
   ```bash
   python main.py
   ```
   Or with uvicorn directly:
   ```bash
   uvicorn main:app --reload --port 8000
   ```

6. Open your browser to `http://127.0.0.1:8000`

## Usage

### Standalone Launch
1. Navigate to `http://127.0.0.1:8000`
2. Click "Launch with Cerner"
3. Log in with Cerner sandbox credentials
4. Select a patient from the patient picker
5. You'll be redirected back to the app with patient context

### EHR Launch
The application supports EHR launch context. Configure your Cerner sandbox to launch the app with:
- Launch URL: `http://127.0.0.1:8000/launch`
- Redirect URI: `http://127.0.0.1:8000/callback`

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Main application page |
| `/launch` | GET | SMART on FHIR launch endpoint |
| `/callback` | GET | OAuth2 callback handler |
| `/api/token-info` | GET | Get token information and patient context |
| `/api/patient/{id}` | GET | Fetch patient demographics |
| `/api/observations` | GET | List vital signs with pagination |
| `/api/observation/{id}` | GET | Get specific observation |
| `/api/observation` | POST | Create new vital sign |

## Blood Pressure Handling

Blood pressure is recorded as a compound FHIR Observation with two components:
- Systolic (LOINC: 8480-6)
- Diastolic (LOINC: 8462-4)

The panel code is 85354-9 (Blood pressure panel with all children optional).

## LOINC Codes Used

| Vital Sign | LOINC Code | Display |
|------------|------------|---------|
| Heart Rate | 8867-4 | Heart rate |
| Temperature | 8310-5 | Body temperature |
| Blood Pressure | 85354-9 | Blood pressure panel |
| Systolic BP | 8480-6 | Systolic blood pressure |
| Diastolic BP | 8462-4 | Diastolic blood pressure |
| Respiratory Rate | 9279-1 | Respiratory rate |
| O2 Saturation | 2708-6 | Oxygen saturation |

## Project Structure

```
fhir-practitioner-app/
├── main.py              # FastAPI application
├── config.py            # Configuration settings (Cerner credentials, LOINC codes)
├── requirements.txt     # Python dependencies
├── README.md           # This file
└── static/
    └── index.html      # Frontend application
```

## Security Notes

- This application uses OAuth2 with PKCE for secure authorization
- Access tokens are stored in server-side sessions (use Redis/database in production)
- The application is configured for Cerner's test sandbox - update credentials for production

## Customization

### Changing the FHIR Server
Update the `CERNER_CONFIG` dictionary in `config.py` with your server's details:
- `client_id`: Your registered application's client ID
- `tenant_id`: Your organization's tenant ID
- `fhir_base_url`: The FHIR server base URL
- `auth_base_url`: The authorization server URL

### Adding New Vital Types
1. Add the LOINC code mapping in `VITAL_CODES` dictionary in `config.py`
2. Add the LOINC to type mapping in `LOINC_MAP` in `index.html`
3. Add configuration in `VITAL_CONFIGS` in `index.html`
4. Add a new vital type option in the form

## License

MIT License

## Author

Built for FHIR SMART on FHIR practitioner application requirements.
