"""
FHIR Practitioner App - Vital Signs Management
A SMART on FHIR application for viewing and creating patient vital signs
"""

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import httpx
import secrets
import hashlib
import base64
import urllib.parse
import json
from datetime import datetime

# Import configuration from separate file
from config import (
    CERNER_CONFIG, 
    SERVER_CONFIG, 
    VITAL_CODES,
    get_well_known_url
)

app = FastAPI(title="FHIR Practitioner App", version="1.0.0")

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory session storage (use Redis/database in production)
sessions: Dict[str, Dict] = {}

# Cache for SMART configuration (keyed by FHIR base URL)
smart_config_cache: Dict[str, Dict] = {}


async def discover_smart_configuration(fhir_base_url: str) -> Dict[str, Any]:
    """
    Discover SMART on FHIR configuration via .well-known/smart-configuration
    Caches the result for subsequent requests to the same server
    """
    # Check cache first
    if fhir_base_url in smart_config_cache:
        return smart_config_cache[fhir_base_url]
    
    well_known_url = get_well_known_url(fhir_base_url)
    
    async with httpx.AsyncClient() as client:
        response = await client.get(
            well_known_url,
            headers={"Accept": "application/json"}
        )
        
        if response.status_code != 200:
            raise HTTPException(
                status_code=500, 
                detail=f"Failed to discover SMART configuration from {well_known_url}: {response.status_code}"
            )
        
        smart_config = response.json()
    
    # Cache the configuration
    smart_config_cache[fhir_base_url] = smart_config
    
    return smart_config


# PKCE helpers
def generate_code_verifier() -> str:
    """Generate a cryptographically random code verifier"""
    return secrets.token_urlsafe(64)[:128]


def generate_code_challenge(verifier: str) -> str:
    """Generate S256 code challenge from verifier"""
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b'=').decode()


def generate_state() -> str:
    """Generate random state parameter"""
    return secrets.token_urlsafe(32)


# Pydantic models
class VitalSignInput(BaseModel):
    type: str  # heart-rate, temperature, blood-pressure, respiratory-rate, oxygen-saturation
    value: Optional[float] = None
    systolic: Optional[float] = None
    diastolic: Optional[float] = None
    unit: Optional[str] = None
    effectiveDateTime: Optional[str] = None


class TokenInfo(BaseModel):
    access_token: str
    token_type: str
    expires_in: int
    scope: str
    patient: Optional[str] = None
    need_patient_banner: Optional[bool] = None


@app.get("/", response_class=HTMLResponse)
async def home():
    """Serve the main application page"""
    try:
        with open("static/index.html", "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(content="<h1>Static files not found. Please ensure static/index.html exists.</h1>", status_code=404)


@app.get("/launch")
async def launch(launch: Optional[str] = None, iss: Optional[str] = None):
    """
    SMART on FHIR Launch endpoint
    Supports both EHR Launch (with launch parameter) and Standalone Launch
    Uses dynamic discovery via .well-known/smart-configuration
    """
    # Determine the FHIR server URL
    # For EHR launch, use the 'iss' parameter; for standalone, use config
    fhir_base_url = iss or CERNER_CONFIG["fhir_base_url"]
    
    # Discover SMART configuration dynamically
    try:
        smart_config = await discover_smart_configuration(fhir_base_url)
    except Exception as e:
        return HTMLResponse(content=f"""
            <html><body>
            <h1>Discovery Error</h1>
            <p>Failed to discover SMART configuration: {str(e)}</p>
            <p>FHIR Server: {fhir_base_url}</p>
            <a href="/">Go Back</a>
            </body></html>
        """, status_code=500)
    
    # Get authorization endpoint from discovery
    auth_url = smart_config.get("authorization_endpoint")
    token_url = smart_config.get("token_endpoint")
    
    if not auth_url or not token_url:
        return HTMLResponse(content=f"""
            <html><body>
            <h1>Configuration Error</h1>
            <p>SMART configuration missing required endpoints</p>
            <p>Authorization endpoint: {auth_url}</p>
            <p>Token endpoint: {token_url}</p>
            <a href="/">Go Back</a>
            </body></html>
        """, status_code=500)
    
    # Generate PKCE parameters
    code_verifier = generate_code_verifier()
    code_challenge = generate_code_challenge(code_verifier)
    state = generate_state()
    
    # Determine if this is EHR launch or standalone launch
    is_ehr_launch = launch is not None
    
    # Use appropriate scopes based on launch type
    scopes = CERNER_CONFIG["ehr_launch_scopes"] if is_ehr_launch else CERNER_CONFIG["standalone_scopes"]
    
    # Store session data including discovered endpoints
    sessions[state] = {
        "code_verifier": code_verifier,
        "launch": launch,
        "iss": fhir_base_url,
        "token_endpoint": token_url,
        "is_ehr_launch": is_ehr_launch
    }
    
    # Build authorization URL
    auth_params = {
        "response_type": "code",
        "client_id": CERNER_CONFIG["client_id"],
        "redirect_uri": CERNER_CONFIG["redirect_uri"],
        "scope": scopes,
        "state": state,
        "aud": fhir_base_url,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256"
    }
    
    # Add launch parameter ONLY for EHR launch
    if is_ehr_launch:
        auth_params["launch"] = launch
    
    full_auth_url = f"{auth_url}?{urllib.parse.urlencode(auth_params)}"
    
    return RedirectResponse(url=full_auth_url)


@app.get("/callback")
async def callback(code: str = None, state: str = None, error: str = None, error_description: str = None):
    """
    OAuth2 callback endpoint
    Exchanges authorization code for access token using discovered token endpoint
    """
    if error:
        return HTMLResponse(content=f"""
            <html><body>
            <h1>Authorization Error</h1>
            <p><strong>{error}</strong>: {error_description}</p>
            <a href="/launch">Try Again</a>
            </body></html>
        """, status_code=400)
    
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing code or state parameter")
    
    # Retrieve session data
    session = sessions.get(state)
    if not session:
        raise HTTPException(status_code=400, detail="Invalid state parameter")
    
    # Use the token endpoint discovered during launch
    token_url = session.get("token_endpoint")
    if not token_url:
        raise HTTPException(status_code=500, detail="Token endpoint not found in session")
    
    token_data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": CERNER_CONFIG["redirect_uri"],
        "client_id": CERNER_CONFIG["client_id"],
        "code_verifier": session["code_verifier"]
    }
    
    async with httpx.AsyncClient() as client:
        response = await client.post(
            token_url,
            data=token_data,
            headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
        
        if response.status_code != 200:
            error_text = response.text
            return HTMLResponse(content=f"""
                <html><body>
                <h1>Token Error</h1>
                <p>Failed to obtain access token: {error_text}</p>
                <a href="/launch">Try Again</a>
                </body></html>
            """, status_code=400)
        
        token_response = response.json()
        
        # Log the full token response for debugging
        print(f"=== TOKEN RESPONSE ===")
        print(f"Keys: {token_response.keys()}")
        print(f"Patient: {token_response.get('patient')}")
        print(f"need_patient_banner: {token_response.get('need_patient_banner')}")
        print(f"Scope: {token_response.get('scope')}")
        print(f"======================")
    
    # Store token in session
    sessions[state]["token"] = token_response
    
    # Redirect to app with session
    return RedirectResponse(url=f"/?session={state}")


@app.get("/api/token-info")
async def get_token_info(session: str):
    """Get token information including patient context"""
    session_data = sessions.get(session)
    if not session_data or "token" not in session_data:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    
    token = session_data["token"]
    
    # Log the token data for debugging
    print(f"Token data keys: {token.keys()}")
    print(f"Patient from token: {token.get('patient')}")
    print(f"need_patient_banner from token: {token.get('need_patient_banner')}")
    
    return {
        "patient": token.get("patient"),
        "need_patient_banner": token.get("need_patient_banner", True),
        "scope": token.get("scope", ""),
        "expires_in": token.get("expires_in", 0),
        "fhir_base_url": session_data.get("iss", CERNER_CONFIG["fhir_base_url"])
    }


@app.get("/api/patient/{patient_id}")
async def get_patient(patient_id: str, session: str):
    """Fetch patient demographics for banner display"""
    session_data = sessions.get(session)
    if not session_data or "token" not in session_data:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    
    access_token = session_data["token"]["access_token"]
    fhir_base_url = session_data.get("iss", CERNER_CONFIG["fhir_base_url"])
    
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{fhir_base_url}/Patient/{patient_id}",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/fhir+json"
            }
        )
        
        if response.status_code != 200:
            raise HTTPException(status_code=response.status_code, detail="Failed to fetch patient")
        
        return response.json()


@app.get("/api/observations")
async def get_observations(
    session: str,
    patient: str,
    category: str = "vital-signs",
    _count: int = Query(default=10, le=100),
    page_url: Optional[str] = None
):
    """
    Fetch vital signs observations with pagination
    """
    session_data = sessions.get(session)
    if not session_data or "token" not in session_data:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    
    access_token = session_data["token"]["access_token"]
    fhir_base_url = session_data.get("iss", CERNER_CONFIG["fhir_base_url"])
    
    # Use pagination URL if provided, otherwise build query
    if page_url:
        url = page_url
    else:
        url = f"{fhir_base_url}/Observation?category={category}&patient={patient}&_count={_count}&_sort=-date"
    
    async with httpx.AsyncClient() as client:
        response = await client.get(
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/fhir+json"
            }
        )
        
        if response.status_code != 200:
            raise HTTPException(status_code=response.status_code, detail="Failed to fetch observations")
        
        return response.json()


@app.get("/api/observation/{observation_id}")
async def get_observation(observation_id: str, session: str):
    """Fetch a specific observation by ID"""
    session_data = sessions.get(session)
    if not session_data or "token" not in session_data:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    
    access_token = session_data["token"]["access_token"]
    fhir_base_url = session_data.get("iss", CERNER_CONFIG["fhir_base_url"])
    
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{fhir_base_url}/Observation/{observation_id}",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/fhir+json"
            }
        )
        
        if response.status_code != 200:
            raise HTTPException(status_code=response.status_code, detail="Failed to fetch observation")
        
        return response.json()

@app.post("/api/observation")
async def create_observation(vital: VitalSignInput, session: str, patient: str):
    """Create a new vital sign observation"""

    session_data = sessions.get(session)
    if not session_data or "token" not in session_data:
        raise HTTPException(status_code=401, detail="Invalid or expired session")

    access_token = session_data["token"]["access_token"]
    fhir_base_url = session_data.get("iss", CERNER_CONFIG["fhir_base_url"])

    effective_dt = (
        vital.effectiveDateTime
        or datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    # Build FHIR Observation resource
    if vital.type == "blood-pressure":
        bp_config = VITAL_CODES["blood-pressure"]

        observation = {
            "resourceType": "Observation",
            "status": "final",
            "category": [{
                "coding": [{
                    "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                    "code": "vital-signs",
                    "display": "Vital Signs"
                }],
                "text": "Vital Signs"
            }],
            "code": {
                "coding": [{
                    "system": "http://loinc.org",
                    "code": bp_config["panel_code"],
                    "display": bp_config["panel_display"]
                }],
                "text": "Blood Pressure"
            },
            "subject": {"reference": f"Patient/{patient}"},
            "effectiveDateTime": effective_dt,
            "component": [
                {
                    "code": {
                        "coding": [{
                            "system": "http://loinc.org",
                            "code": bp_config["systolic"]["code"],
                            "display": bp_config["systolic"]["display"]
                        }],
                        "text": "Systolic Blood Pressure"
                    },
                    "valueQuantity": {
                        "value": vital.systolic,
                        "unit": bp_config["unit"],
                        "system": "http://unitsofmeasure.org",
                        "code": bp_config["unit_code"]
                    }
                },
                {
                    "code": {
                        "coding": [{
                            "system": "http://loinc.org",
                            "code": bp_config["diastolic"]["code"],
                            "display": bp_config["diastolic"]["display"]
                        }],
                        "text": "Diastolic Blood Pressure"
                    },
                    "valueQuantity": {
                        "value": vital.diastolic,
                        "unit": bp_config["unit"],
                        "system": "http://unitsofmeasure.org",
                        "code": bp_config["unit_code"]
                    }
                }
            ]
        }

    else:
        vital_config = VITAL_CODES.get(vital.type)
        if not vital_config:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown vital type: {vital.type}"
            )

        observation = {
    "resourceType": "Observation",
    "status": "final",
    "category": [
        {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                    "code": "vital-signs",
                    "display": "Vital Signs"
                }
            ],
            "text": "Vital Signs"
        }
    ],
    "code": {
        "coding": [
            {
                "system": "http://loinc.org",
                "code": "69000-8",
                "display": "Heart rate by Pulse oximetry"
            }
        ],
        "text": "Heart rate"
    },
    "subject": {
        "reference": "Patient/12724065"
    },
        
    "effectiveDateTime": "2025-12-14T01:15:18.757Z",
    "valueQuantity": {
        "value": 78,
        "unit": "bpm",
        "system": "http://unitsofmeasure.org",
        "code": "{beats}/min"
    }
}

    # POST to FHIR server
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{fhir_base_url}/Observation",
                json=observation,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/fhir+json"
                }
            )

        if response.status_code not in (200, 201):
            raise HTTPException(
                status_code=response.status_code,
                detail=f"Cerner rejected the observation: {response.text}"
            )

        return response.json()

    except httpx.ReadTimeout:
        raise HTTPException(
            status_code=504,
            detail="FHIR server timeout. Please try again."
        )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Network error connecting to FHIR server: {exc}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Unexpected error: {str(e)}"
        )



@app.get("/api/config")
async def get_config():
    """Return public configuration for frontend"""
    return {
        "client_id": CERNER_CONFIG["client_id"],
        "fhir_base_url": CERNER_CONFIG["fhir_base_url"],
        "launch_url": "/launch"
    }


# Mount static files
app.mount("/static", StaticFiles(directory="static"), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        app, 
        host=SERVER_CONFIG["host"], 
        port=SERVER_CONFIG["port"]
    )
