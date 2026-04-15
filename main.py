import os
import re
import json
import requests
from requests.auth import HTTPBasicAuth
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

load_dotenv()

# ─────────────────────────────────────────
# APP SETUP
# ─────────────────────────────────────────
app = FastAPI(title="SAP AI Copilot API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─────────────────────────────────────────
# SARVAM AI CONFIGURATION
# ─────────────────────────────────────────

SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "your_api_key_here")

def get_ai_reply(user_msg: str) -> str:
    """Get a smart AI response using Sarvam AI (Great for Hindi/Hinglish)."""
    try:
        if not SARVAM_API_KEY or SARVAM_API_KEY == "your_api_key_here":
            return "⚠️ Sarvam AI API key is missing. Please add it to your .env file."

        url = "https://api.sarvam.ai/v1/chat/completions"

        headers = {
            "Authorization": f"Bearer {SARVAM_API_KEY}",
            "Content-Type": "application/json"
        }

        payload = {
            "model": "sarvam-m",   # High quality Indian language model
            "messages": [
                {
                    "role": "system",
                    "content": "You are a smart SAP assistant. Understand Hindi, Hinglish and English. Answer concisely and professionally."
                },
                {
                    "role": "user",
                    "content": user_msg
                }
            ]
        }

        response = requests.post(url, json=payload, headers=headers, timeout=20)
        
        if response.status_code != 200:
            print(f"[SARVAM ERROR] HTTP {response.status_code}: {response.text}")
            return "⚠️ AI service is currently experiencing issues."

        data = response.json()
        return data["choices"][0]["message"]["content"]

    except Exception as e:
        print("[SARVAM ERROR]:", e)
        return "⚠️ AI temporarily unavailable"

def understand_query(user_msg: str) -> dict:
    """Use Sarvam AI to extract intent, material, and keyword from query."""
    prompt = f"""Extract SAP query intent from this message.
User message: {user_msg}

Return ONLY valid JSON (no markdown, no explanation):
{{
  "intent": "stock",
  "material": null,
  "keyword": null
}}

Rules:
- intent: 'stock' for inventory/material queries, else 'general'
- material: an SAP material number if mentioned, else null
- keyword: product type (wire, bearing, bolt, cable, pipe, ap, etc.) if mentioned, else null"""

    try:
        if not SARVAM_API_KEY or SARVAM_API_KEY == "your_api_key_here":
            is_stock = any(w in user_msg.lower() for w in STOCK_KEYWORDS)
            return {"intent": "stock" if is_stock else "general", "material": None, "keyword": None}

        url = "https://api.sarvam.ai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {SARVAM_API_KEY}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": "sarvam-m",
            "messages": [
                {"role": "system", "content": "You are a rigid SAP JSON parser. Output STRICT JSON only. Nothing else."},
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.1
        }
        response = requests.post(url, json=payload, headers=headers, timeout=12)

        if response.status_code == 200:
            text = response.json().get("choices", [{}])[0].get("message", {}).get("content", "").strip()
            
            # Clean possible markdown format
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
            
            parsed = json.loads(text)

            for key in ["material", "keyword"]:
                val = parsed.get(key)
                if val in ["optional", "null", "none", "", "N/A", None]:
                    parsed[key] = None
            return parsed
    except Exception as e:
        print(f"[INTENT ERROR] {str(e)}")

    # Fallback: simple keyword extraction
    is_stock = any(w in user_msg.lower() for w in STOCK_KEYWORDS)
    return {"intent": "stock" if is_stock else "general", "material": None, "keyword": None}

# ─────────────────────────────────────────
# SAP CONFIG
# ─────────────────────────────────────────
SAP_URL = "http://80.0.1.143:8000/sap/opu/odata/sap/ZCDS_MARD_MAKT_CDS/ZCDS_MARD_MAKT"
SAP_USER = "7807"
SAP_PASS = "Chiranjib@123"

STOCK_KEYWORDS = [
    "stock", "material", "inventory", "kitna", "batao", "dikhao",
    "chahiye", "bearing", "wire", "bolt", "cable", "pipe", "item",
    "goods", "warehouse", "store", "quantity", "available"
]

HINDI_WORDS = ["hai", "batao", "dikhao", "kya", "kitna", "chahiye", "pada", "sab", "sare", "nahi"]

# ─────────────────────────────────────────
# SAP DATA FETCH
# ─────────────────────────────────────────
from collections import defaultdict

def extract_material_type_smart(item: dict) -> str:
    """Dynamically scan SAP dictionary to extract material type without hardcoding."""
    # 1. Broadly check known standards immediately
    for known_key in ["mtart", "material_type", "zz_type", "matkl", "ap_status"]:
        val = item.get(known_key)
        if val and isinstance(val, str) and val.strip():
            return val.strip().upper()

    # 2. Heuristically scan ALL keys for SAP-style indicators
    for k, v in item.items():
        if not v or not isinstance(v, str):
            continue
        key_lower = k.lower()
        val_upper = v.strip().upper()
        
        if "AP ITEM" in val_upper:
            return val_upper
            
        if "type" in key_lower or "art" in key_lower or "grp" in key_lower:
            return val_upper

    return "UNKNOWN"

def get_stock_smart(user_msg: str, parsed: dict = None) -> str:
    try:
        if not parsed:
            parsed = understand_query(user_msg)
        material_filter = parsed.get("material")
        keyword_filter = parsed.get("keyword")
        if keyword_filter:
            keyword_filter = keyword_filter.lower().strip()

        reply_lang = "Hindi" if any(w in user_msg.lower() for w in HINDI_WORDS) else "English"

        print(f"[SAP] Fetching stock | material={material_filter} | keyword={keyword_filter}")

        url = f"{SAP_URL}?$format=json&$filter=werks eq '1024'&sap-client=800"
        response = requests.get(
            url,
            auth=HTTPBasicAuth(SAP_USER, SAP_PASS),
            headers={"Accept": "application/json"},
            timeout=30
        )

        if response.status_code == 401:
            return "SAP authentication failed. Check credentials."
        if response.status_code != 200:
            return f"SAP Error: HTTP {response.status_code}"

        data = response.json()
        results = data.get("d", {}).get("results", [])

        if not results:
            return "No data returned from SAP. The server responded but returned empty results."

        # ─────────────────────────────────────
        # 🔥 SMART FILTERS (NEW AP/LOW/ZERO LOGIC)
        # ─────────────────────────────────────
        user_lower = user_msg.lower()
        is_ap = "ap" in user_lower.split() or "ap materials" in user_lower
        is_low = "low" in user_lower
        is_zero = "zero" in user_lower

        limit = 20
        if any(w in user_lower for w in ["all", "sab", "sare", "everything"]):
            limit = 9999
        else:
            m = re.search(r'\b(\d+)\b', user_lower)
            if m:
                limit = int(m.group(1))

        # ─────────────────────────────────────
        # 🔥 GROUP BY MATERIAL + AGGREGATE SLOC
        # ─────────────────────────────────────
        materials = defaultdict(lambda: {
            "desc": "",
            "slocs": [],
            "total": 0,
            "ap_status": ""
        })

        for item in results:
            mat = item.get("matnr", "")
            desc = item.get("material_description", "")
            sloc = item.get("lgort", "N/A")
            stock = float(item.get("Unrestricted_Use_Stock", 0) or 0)
            # Extract AP Status dynamically (handles ANY SAP system)
            ap_status = extract_material_type_smart(item)

            # Skip zero stock by default unless user explicitly asks for zero
            if stock <= 0 and not is_zero:
                continue
                
            # Material/Keyword text filters
            if material_filter and material_filter != mat:
                continue
            if keyword_filter and keyword_filter not in desc.lower():
                continue

            # Fully Safetied AP Filter mid-loop
            if is_ap:
                if not ap_status or "AP" not in ap_status:
                    continue
            materials[mat]["desc"] = desc
            materials[mat]["ap_status"] = ap_status
            if stock > 0 or is_zero:
                materials[mat]["slocs"].append((sloc, stock))
            materials[mat]["total"] += stock

        # ─────────────────────────────────────
        # 🔥 FORMAT GROUPED OUTPUT WITH FILTERS
        # ─────────────────────────────────────
        header = "📊 Stock Summary (SLoc-wise):\n" if reply_lang == "English" else "📊 Stock Ka Summary (SLoc-wise):\n"
        output = header
        count = 0

        for mat, info in materials.items():
            total_val = info["total"]
            
            # Post-Grouping Smart Filters
            if is_low and total_val >= 50:
                continue
            if is_zero and total_val != 0:
                continue

            # Sort SLocs by quantity (highest first)
            info["slocs"].sort(key=lambda x: x[1], reverse=True)

            output += f"\n📦 Material: {mat}"
            output += f"\n📝 {info['desc']}"
            output += f"\n🏷️ Type: {info['ap_status']}"
            
            if info["slocs"]:
                output += "\n📍 SLoc-wise Stock:"
                for sloc, qty in info["slocs"]:
                    output += f"\n   - {sloc} → {int(qty)}"
            else:
                output += "\n📍 SLoc-wise Stock: None"

            output += f"\n📊 Total: {int(total_val)}"

            # 🔥 Low stock alert
            if total_val > 0 and total_val < 50:
                output += "\n⚠️ Low Stock Alert!"

            output += "\n"

            count += 1
            if count >= limit:
                break

        if count == 0:
            msg = "Koi matching material nahi mila (filter criteria excluded results)" if reply_lang == "Hindi" else "No matching materials found (filter criteria excluded results)."
            return msg

        output += f"\n✅ {count} material(s) displayed."

        # Try to add AI summary if we have small result set
        if count <= 15:
            try:
                url = "https://api.sarvam.ai/v1/chat/completions"
                headers = {"Authorization": f"Bearer {SARVAM_API_KEY}", "Content-Type": "application/json"}
                summary_prompt = f"Summarize this SAP stock data in 2-3 concise lines for a business user:\n{output}\nBe specific about quantities, point out abnormal high/zero limits, and be short."
                payload = {
                    "model": "sarvam-m",
                    "messages": [{"role": "user", "content": summary_prompt}],
                    "temperature": 0.4
                }
                res = requests.post(url, json=payload, headers=headers, timeout=12)
                if res.status_code == 200:
                    s_text = res.json().get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                    if s_text:
                        output += f"\n\n🤖 AI Summary: {s_text}"
            except Exception:
                pass  # Summary is optional — skip if API errors

        return output

    except requests.Timeout:
        return "SAP server timed out (30s). The SAP system may be slow or unreachable."
    except requests.ConnectionError:
        return "Cannot connect to SAP server. Check if SAP is accessible on your network."
    except Exception as e:
        print(f"[SAP ERROR] {e}")
        return f"SAP Error: {str(e)}"

# ─────────────────────────────────────────
# CHAT ENDPOINT
# ─────────────────────────────────────────
@app.post("/chat")
async def chat_api(request: Request):
    try:
        data = await request.json()
        user_msg = data.get("message", "").strip()
        print(f"[CHAT] >> {user_msg}")

        if not user_msg:
            return JSONResponse(content={"reply": "Please type a message."})

        # ─────────────────────────────────────────
        # AI AUTO INTENT DETECTION: Smart Routing 
        # ─────────────────────────────────────────
        parsed = understand_query(user_msg)
        intent = parsed.get("intent", "general")

        if intent == "stock":
            print(f"[INTENT] AI routed to SAP Data Logic -> {parsed}")
            reply = get_stock_smart(user_msg, parsed=parsed)
        else:
            print("[INTENT] AI routed to General Chat Logic")
            reply = get_ai_reply(user_msg)

        print(f"[CHAT] Reply ({len(reply)} chars)")
        return JSONResponse(content={"reply": reply})

    except Exception as e:
        print(f"[CHAT ERROR] {e}")
        return JSONResponse(content={"reply": f"Backend error: {str(e)}"})

# ─────────────────────────────────────────
# HEALTH CHECK
# ─────────────────────────────────────────
@app.get("/")
async def root():
    return {
        "status": "SAP AI Copilot API running",
        "ai_key": "configured" if SARVAM_API_KEY else "missing",
        "docs": "/docs"
    }
