"""Point d'entrée dual-port : HTTP local (PC hôte) + HTTPS LAN Wi-Fi (téléphones avec micro)."""
from __future__ import annotations

import asyncio
import logging
import sys

import uvicorn

from backend.certs import ensure_tls_certificate
from backend.config import get_lan_ip, settings
from backend.llama_service import llama_service
from backend.main import app

logger = logging.getLogger("chroniques.launcher")


async def run_dual_servers() -> None:
    lan_ip = get_lan_ip()
    https_port = int(settings.get("https_port", 8443))
    http_port = int(settings.get("http_port", 8000))

    cert_path, key_path = ensure_tls_certificate(lan_ip)

    print("\n" + "=" * 68)
    print("  CHRONIQUES — Maître du Jeu IA Local (RTX 5070 + Multi-Voix)")
    print("=" * 68)
    print(f"  Table PC (sans alerte HTTPS) : http://localhost:{http_port}")
    print(f"  Téléphones / Wi-Fi (Micro!)  : https://{lan_ip}:{https_port}/?mode=player")
    print(f"  Cerveau LLM actif            : {llama_service.active_backend()} — {llama_service.active_model_label()}")
    print(f"  TTS Multi-voix Streaming GPU : {settings.get('tts_engine')} (FasterQwen3TTS PCM)")
    print(f"  STT Reconnaissance vocale    : faster-whisper ({settings.get('stt_model')} sur {settings.get('stt_device')})")
    print("=" * 68)
    print("  Astuce téléphones : scannez le QR Code dans l'interface PC, puis")
    print("  acceptez le certificat local une seule fois pour activer le micro.\n")

    cfg_https = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=https_port,
        ssl_certfile=str(cert_path),
        ssl_keyfile=str(key_path),
        log_level="info",
    )
    cfg_http = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=http_port,
        log_level="warning",
    )

    srv_https = uvicorn.Server(cfg_https)
    srv_http = uvicorn.Server(cfg_http)

    await asyncio.gather(srv_https.serve(), srv_http.serve())


if __name__ == "__main__":
    try:
        asyncio.run(run_dual_servers())
    except KeyboardInterrupt:
        print("\nArrêt de Chroniques. À bientôt, aventuriers !")
        sys.exit(0)
