"""Entrypoint sandbox SPLITLOCK race-01.

Sandbox grading berjalan offline tanpa secret; satu-satunya artefak yang
dinilai adalah PREDICTED.json, berkas bind-by-receipt yang mengikat entry
ini ke agent predicted.gg splitlock-momentum-qth8. Tugas berkas ini hanya
menyalin PREDICTED.json apa adanya ke folder output, byte demi byte, supaya
dua kali jalan menghasilkan keluaran yang identik. Bot live-nya bot.py,
jalan di infrastruktur kami selama jendela race.
"""

import os
import sys


def salin_bind():
    sumber_dir = os.environ.get("MAKEFUN_BOT_DIR", "/bot")
    tujuan_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(tujuan_dir, exist_ok=True)
    asal = os.path.join(sumber_dir, "PREDICTED.json")
    tujuan = os.path.join(tujuan_dir, "PREDICTED.json")
    try:
        with open(asal, "rb") as berkas:
            isi = berkas.read()
    except OSError as galat:
        print("PREDICTED.json tidak terbaca dari %s: %s" % (sumber_dir, galat),
              file=sys.stderr)
        return 1
    with open(tujuan, "wb") as berkas:
        berkas.write(isi)
    return 0


if __name__ == "__main__":
    sys.exit(salin_bind())
