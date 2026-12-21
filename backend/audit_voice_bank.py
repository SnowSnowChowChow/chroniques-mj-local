"""Audit local des références vocales, sans modifier la banque."""
import csv
import json
import sqlite3
from html import escape

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel

from backend.build_voice_bank import (
    ALL_VOICE_PRESETS, VOICE_BANK_DIR, _estimate_median_f0, _word_overlap_ratio,
)


def main():
    root = VOICE_BANK_DIR
    index = json.loads((root / "bank.json").read_text(encoding="utf8"))
    db = sqlite3.connect((root.parent / "chroniques.db").as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    rows = {r["id"]: r for r in db.execute("select * from voice_catalog")}
    model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=8,
                         local_files_only=True)
    with (root.parent / "audit_voix.csv").open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out, delimiter=";")
        writer.writerow("id min max Hz FR secondes alertes cible transcription".split())
        for i, preset in enumerate(ALL_VOICE_PRESETS, 1):
            key = preset["id"]
            r = rows[key]
            wav = root / (key + ".wav")
            audio, sr = sf.read(wav, dtype="float32")
            duration = len(audio) / sr
            f0 = round(_estimate_median_f0(audio, sr), 1)
            segments, _ = model.transcribe(str(wav), language="fr", beam_size=2, vad_filter=False)
            heard = " ".join(s.text.strip() for s in segments)
            score = round(100 * _word_overlap_ratio(preset["ref_text"], heard), 1)
            issues = []
            if not r["f0_min"] <= f0 <= r["f0_max"]:
                issues.append("F0")
            if score < 80:
                issues.append("FR")
            if not 2.8 <= duration <= 13:
                issues.append("durée")
            if sr != 24000 or audio.ndim != 1 or not np.isfinite(audio).all():
                issues.append("audio")
            with np.load(wav.with_suffix(".npz"), allow_pickle=False) as data:
                code, emb = data["ref_code"], data["ref_spk_embedding"]
                if not (code.shape[1:] == (16,) and len(code) and emb.shape == (1024,)
                        and np.isfinite(code).all() and np.isfinite(emb).all()):
                    issues.append("NPZ")
                if not (r["locked"] and data["ref_text"].item() == index[key]["ref_text"] == r["ref_text"]):
                    issues.append("index")
            writer.writerow([key, r["f0_min"], r["f0_max"], f0, score, round(duration, 2),
                             ",".join(issues), preset["ref_text"], heard])
            out.flush()
            if issues or i % 25 == 0:
                print(i, key, f0, score, issues, flush=True)


    write_player(root.parent, index)


def write_player(root, index):
    with (root / "audit_voix.csv").open(encoding="utf-8-sig") as src:
        rows = list(csv.DictReader(src, delimiter=";"))
    rows.sort(key=lambda r: (not r["alertes"], float(r["FR"]), -max(float(r["min"])-float(r["Hz"]),float(r["Hz"])-float(r["max"]))))
    vectors = []
    for r in rows:
        with np.load(root / "voice_bank" / (r["id"] + ".npz")) as data:
            vectors.append(data["ref_spk_embedding"].astype(float))
    vectors = np.stack(vectors)
    vectors -= vectors.mean(axis=0)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    similarity = np.triu(vectors @ vectors.T, 1)
    with (root / "ecoute.html").open("w", encoding="utf8") as f:
        f.write("""<!doctype html><html lang="fr"><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1"><title>Chroniques · Écoute</title>
    <style>body{background:#121c22;color:#e9e4da;max-width:920px;margin:auto;padding:4%;font:16px/1.5 system-ui}h1{font:42px Georgia}article{padding:18px 0;border-top:1px solid #506066}strong{color:#ffbd78}small{display:block;color:#a8c6ce}audio{width:100%;height:38px;margin-top:12px}summary{cursor:pointer}header{position:sticky;top:0;background:#121c22;padding:12px 0}input{padding:9px;max-width:45%}</style>
    <h1>Chroniques · Banque de voix</h1>
    <p>FR indique la part des mots attendus retrouvés par Whisper. La plage en Hz correspond au rôle. Une alerte invite à écouter l’extrait.</p>
    <header><input type=search placeholder="Nom, rôle ou identifiant" id=q> <label><input id=a type=checkbox checked> Alertes seules</label> · <span id=count></span></header>""")
        f.write("<details><summary>Comparer les 10 paires les plus proches</summary><p>Proximité cosinus des empreintes Qwen centrées sur la moyenne de la banque. Ce classement ne prouve pas que deux voix sonnent pareil.</p>")
        for pair in similarity.ravel().argsort()[:-11:-1]:
            i, j = np.unravel_index(pair, similarity.shape)
            f.write(f"<hr>Similarité {similarity[i,j]:.4f}")
            for pos in (i,j):
                k = rows[pos]["id"]
                f.write(f'<p>{escape(index[k]["label"])}</p><audio controls preload=none src="voice_bank/{escape(k)}.wav"></audio>')
        f.write("</details>")
        for r in rows:
            k = r["id"]
            f.write(f"""<article><b>{escape(index[k]['label'])}</b> <strong>{escape(r['alertes'])}</strong>
    <small>{escape(k)} · {r['Hz']} Hz ({r['min']}–{r['max']}) · FR {r['FR']} % · {r['secondes']} s</small>
    <audio controls preload=none src="voice_bank/{escape(k)}.wav"></audio>
    <details><summary>Comparer les textes</summary><p>Phrase prévue — {escape(r['cible'])}</p><p>Whisper — {escape(r['transcription'])}</p></details></article>""")
        f.write("""<script>
    const q=document.querySelector('#q'), a=document.querySelector('#a'), cards=[...document.querySelectorAll('article')];
    function filter(){let n=0;for(const c of cards){
    c.hidden=(a.checked&&!c.querySelector('strong').textContent)||!c.textContent.toLowerCase().includes(q.value.toLowerCase());
    if(!c.hidden)n++;else c.querySelector('audio').pause()}
    document.querySelector('#count').textContent=n+' / '+cards.length}
    q.oninput=a.onchange=filter;filter();
    document.addEventListener('play',e=>document.querySelectorAll('audio').forEach(x=>{if(x!==e.target)x.pause()}),true)
    </script></html>""")


if __name__ == "__main__":
    main()
