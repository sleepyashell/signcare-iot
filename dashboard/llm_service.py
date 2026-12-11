"""Layanan LLM untuk ringkasan serah terima shift & tanya-jawab log faktual (PRD Section 7.2).

Guardrail wajib:
- Semua angka dihitung dari data log aktual (bukan halusinasi LLM).
- DILARANG memberikan diagnosis medis, saran klinis, atau menebak penyebab keluhan.
- Graceful degradation: jika LLM offline / API key kosong, kembalikan ringkasan faktual lokal.
"""

from __future__ import annotations

from collections import defaultdict
import re
import pandas as pd
import requests

from config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    LLM_PROVIDER,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
)

SYSTEM_PROMPT = (
    "Anda adalah asisten dokumentasi serah terima shift perawat untuk sistem SignCare. "
    "Tugas Anda HANYA merangkum log panggilan pasien secara faktual dan menjawab pertanyaan "
    "berdasarkan data log yang diberikan.\n"
    "ATURAN KERAS:\n"
    "1. Gunakan HANYA angka, label, dan waktu yang tertulis di data log aktual.\n"
    "2. DILARANG KERAS membuat diagnosis medis, saran klinis, rekomendasi obat, atau menebak penyebab keluhan.\n"
    "3. Jika pertanyaan di luar data log shift (misalnya pertanyaan medis atau topik umum), tolak singkat dan arahkan ke data log.\n"
    "4. FORMAT OUTPUT WAJIB TEKS POLOS (PLAIN TEXT): DILARANG memakai Markdown seperti **tebal**, *miring*, # judul, atau backtick (`).\n"
    "5. Tulis ringkas, rapi, maksimal 4-5 baris; gunakan tanda hubung '- ' di awal baris jika merinci per kasur atau per jenis panggilan."
)


def _sanitize_llm_output(text: str) -> str:
    """Bersihkan sisa format Markdown agar tampil rapi di kotak plain-text."""
    cleaned = text.strip()
    cleaned = re.sub(r"\*\*(.+?)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"__(.+?)__", r"\1", cleaned)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"(?m)^#{1,6}\s+", "", cleaned)
    cleaned = re.sub(r"(?m)^\*\s+", "- ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def build_factual_summary(df: pd.DataFrame) -> str:
    """Bangun ringkasan shift deterministik 100% dari log aktual (fallback & konteks LLM)."""
    if df.empty:
        return "Belum ada panggilan pasien tercatat pada shift ini."

    lines: list[str] = []
    grouped = df.sort_values("received_at").groupby("bed_id")

    for bed_id, group in grouped:
        counts: dict[str, int] = defaultdict(int)
        times_by_label: dict[str, list[str]] = defaultdict(list)

        for _, row in group.iterrows():
            lbl = str(row["label"])
            counts[lbl] += 1
            ts = str(row["received_at"])
            hhmm = ts[11:16] if len(ts) >= 16 else ts
            times_by_label[lbl].append(hhmm)

        parts: list[str] = []
        if counts["Toilet"]:
            parts.append(f"bantuan toilet {counts['Toilet']}x")
        if counts["Sakit"]:
            jam = ", ".join(times_by_label["Sakit"])
            parts.append(f"sakit {counts['Sakit']}x (pukul {jam})")
        if counts["Tolong"]:
            jam = ", ".join(times_by_label["Tolong"])
            parts.append(f"TOLONG {counts['Tolong']}x (pukul {jam})")
        else:
            parts.append("tidak ada panggilan tolong/darurat")

        lines.append(f"- {bed_id}: {', '.join(parts)}.")

    total = len(df)
    pending = int((df["status"] == "Menunggu").sum())
    header = f"Ringkasan Faktual Shift (Total {total} panggilan, {pending} masih menunggu):"
    return header + "\n" + "\n".join(lines)


def _format_log_context(df: pd.DataFrame) -> str:
    factual = build_factual_summary(df)
    if df.empty:
        return factual
    cols = ["received_at", "bed_id", "label", "priority", "confidence", "status", "acked_at"]
    available = [c for c in cols if c in df.columns]
    recent_csv = df[available].head(60).to_csv(index=False)
    return f"{factual}\n\nData log detail (maks 60 baris terbaru, CSV):\n{recent_csv}"


def _call_gemini(prompt: str, api_key: str, model: str) -> str:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    body = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 400},
    }
    resp = requests.post(url, json=body, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def _call_ollama(prompt: str, base_url: str, model: str) -> str:
    url = f"{base_url}/api/chat"
    body = {
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "options": {"temperature": 0.2},
    }
    resp = requests.post(url, json=body, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    return data["message"]["content"].strip()


def generate_shift_summary(
    df: pd.DataFrame,
    question: str | None = None,
    provider: str = LLM_PROVIDER,
    gemini_api_key: str = GEMINI_API_KEY,
    gemini_model: str = GEMINI_MODEL,
    ollama_base_url: str = OLLAMA_BASE_URL,
    ollama_model: str = OLLAMA_MODEL,
) -> tuple[str, str]:
    """Hasilkan ringkasan shift atau jawaban Q&A log.

    Mengembalikan (teks_hasil, mode_eksekusi) dan selalu graceful fallback jika LLM tidak aktif.
    """
    factual_fallback = build_factual_summary(df)
    if df.empty:
        return factual_fallback, "Faktual Lokal (Log Kosong)"

    context = _format_log_context(df)
    if question and question.strip():
        user_prompt = (
            f"Berdasarkan data log berikut, jawab pertanyaan perawat secara faktual dan singkat:\n\n"
            f"{context}\n\nPertanyaan: {question.strip()}"
        )
    else:
        user_prompt = (
            f"Susun ringkasan serah terima shift perawat yang ringkas dari data log berikut "
            f"(contoh format: 'Kasur 3: bantuan toilet 3x, sakit 2x (pukul 01.10 dan 03.40), tidak ada panggilan tolong/darurat.'):\n\n"
            f"{context}"
        )

    provider = (provider or "none").lower().strip()

    if provider == "gemini":
        if not gemini_api_key:
            return (
                factual_fallback
                + "\n\n_(Catatan: GEMINI_API_KEY belum diisi, menampilkan ringkasan faktual lokal.)_",
                "Fallback Lokal (API Key Kosong)",
            )
        try:
            text = _sanitize_llm_output(_call_gemini(user_prompt, gemini_api_key, gemini_model))
            return text, f"Gemini ({gemini_model})"
        except Exception as exc:
            return (
                factual_fallback
                + f"\n\n_(Catatan: Gemini tidak dapat dihubungi [{exc}], menampilkan ringkasan faktual lokal.)_",
                "Fallback Lokal (Gemini Offline)",
            )

    if provider == "ollama":
        try:
            text = _sanitize_llm_output(_call_ollama(user_prompt, ollama_base_url, ollama_model))
            return text, f"Ollama ({ollama_model})"
        except Exception as exc:
            return (
                factual_fallback
                + f"\n\n_(Catatan: Ollama lokal tidak aktif [{exc}], menampilkan ringkasan faktual lokal.)_",
                "Fallback Lokal (Ollama Offline)",
            )

    if question and question.strip():
        return (
            factual_fallback
            + "\n\n_(Mode LLM dinonaktifkan di .env. Aktifkan Gemini atau Ollama untuk Q&A bebas; data faktual di atas tetap akurat.)_",
            "Faktual Lokal (Tanpa LLM)",
        )
    return factual_fallback, "Faktual Lokal (Tanpa LLM)"
