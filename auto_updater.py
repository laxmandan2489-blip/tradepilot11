"""
TradePilot11 v4.5 - One-Tap Telegram ZIP Auto-Updater (via GitHub Git Data API)
Allows the owner (strictly verified by TELEGRAM_CHAT_ID) to send/forward ANY update .zip
directly to the Telegram Bot. The bot unzips it in memory, pushes ALL files in ONE single
atomic commit to GitHub, and Render automatically redeploys in ~2 minutes!
"""

from __future__ import annotations

import base64
import io
import os
import zipfile
from typing import Any, Dict, List

import requests

ALLOWED_EXTENSIONS = {".py", ".html", ".txt", ".yaml", ".yml", ".example", ".md"}


def push_zip_to_github(zip_bytes: bytes, commit_message: str = "Auto-update via Telegram Bot") -> Dict[str, Any]:
    """
    Extract safe code files from zip_bytes and commit ALL of them in ONE single atomic commit
    to the configured GitHub repository (triggering 1 clean Render auto-redeploy).
    """
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPO", "laxmandan2489-blip/tradepilot11").strip()
    branch = os.getenv("GITHUB_BRANCH", "main").strip()

    if not token:
        return {
            "ok": False,
            "error": "GITHUB_TOKEN Render ke Environment Variables me set nahi hai. Ek baar GITHUB_TOKEN add kar dein, uske baad har ZIP seedha Telegram se auto-update hogi!",
        }

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    api_base = f"https://api.github.com/repos/{repo}"

    # 1. Extract safe files from ZIP (flatten root folder if nested)
    files_to_commit: Dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename.replace("\\", "/").strip("/")
                # Take basename if flat or strip top-level wrapper folder
                parts = name.split("/")
                rel = parts[-1] if len(parts) <= 2 else "/".join(parts[1:])
                if not rel or rel.startswith("__MACOSX") or "__pycache__" in rel or rel.endswith(".pyc"):
                    continue
                ext = "." + rel.rsplit(".", 1)[-1].lower() if "." in rel else ""
                if ext not in ALLOWED_EXTENSIONS and rel != ".env.example":
                    continue
                files_to_commit[rel] = zf.read(info.filename)
    except Exception as exc:
        return {"ok": False, "error": f"ZIP file padhne me error aaya: {exc}"}

    if not files_to_commit:
        return {"ok": False, "error": "Is ZIP me koi valid code file (.py/.html/.txt) nahi mili."}

    try:
        # 2. Get latest commit SHA on branch
        r_ref = requests.get(f"{api_base}/git/ref/heads/{branch}", headers=headers, timeout=10)
        if r_ref.status_code != 200:
            return {"ok": False, "error": f"GitHub repo/branch access fail ({r_ref.status_code}): {r_ref.text[:160]}"}
        latest_commit_sha = r_ref.json()["object"]["sha"]

        # 3. Get base tree SHA
        r_commit = requests.get(f"{api_base}/git/commits/{latest_commit_sha}", headers=headers, timeout=10)
        base_tree_sha = r_commit.json()["tree"]["sha"]

        # 4. Create blobs for each file in ZIP
        tree_entries: List[Dict[str, str]] = []
        for path, content_bytes in files_to_commit.items():
            b64 = base64.b64encode(content_bytes).decode("ascii")
            r_blob = requests.post(
                f"{api_base}/git/blobs",
                headers=headers,
                json={"content": b64, "encoding": "base64"},
                timeout=12,
            )
            if r_blob.status_code not in (200, 201):
                return {"ok": False, "error": f"Blob upload failed for {path}: {r_blob.status_code}"}
            tree_entries.append({
                "path": path,
                "mode": "100644",
                "type": "blob",
                "sha": r_blob.json()["sha"],
            })

        # 5. Create new Git tree
        r_tree = requests.post(
            f"{api_base}/git/trees",
            headers=headers,
            json={"base_tree": base_tree_sha, "tree": tree_entries},
            timeout=12,
        )
        if r_tree.status_code not in (200, 201):
            return {"ok": False, "error": f"Git tree creation failed: {r_tree.status_code}"}
        new_tree_sha = r_tree.json()["sha"]

        # 6. Create single atomic commit
        r_new_commit = requests.post(
            f"{api_base}/git/commits",
            headers=headers,
            json={"message": commit_message, "tree": new_tree_sha, "parents": [latest_commit_sha]},
            timeout=12,
        )
        if r_new_commit.status_code not in (200, 201):
            return {"ok": False, "error": f"Commit creation failed: {r_new_commit.status_code}"}
        new_commit_sha = r_new_commit.json()["sha"]

        # 7. Fast-forward branch ref -> Render detects 1 commit and auto-redeploys!
        r_upd = requests.patch(
            f"{api_base}/git/refs/heads/{branch}",
            headers=headers,
            json={"sha": new_commit_sha},
            timeout=12,
        )
        if r_upd.status_code != 200:
            return {"ok": False, "error": f"Branch update failed: {r_upd.status_code}"}

        return {
            "ok": True,
            "repo": repo,
            "commit_sha": new_commit_sha[:7],
            "files_updated": sorted(files_to_commit.keys()),
        }
    except Exception as exc:
        return {"ok": False, "error": f"GitHub push error: {exc}"}
