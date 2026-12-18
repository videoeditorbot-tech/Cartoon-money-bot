"""
نقطة التشغيل. بشغّل البوت داخل "حارس": لو العملية وقعت (خطأ غير متوقع، نفاد ذاكرة...) يرجّعها تلقائياً
بعد ثواني، والحلقة الناقصة بتكمّل لوحدها (job_state + on_startup).
SUPERVISE=false لتشغيل البوت مباشرة من غير حارس.
"""
import os
import signal
import subprocess
import sys
import time


def _run_bot() -> None:
    from bot.telegram_bot import main
    main()


def _supervise() -> int:
    stopping = {"flag": False}
    child: dict = {"p": None}

    def _forward(signum, _frame):
        stopping["flag"] = True
        p = child["p"]
        if p and p.poll() is None:
            p.send_signal(signum)

    signal.signal(signal.SIGTERM, _forward)
    signal.signal(signal.SIGINT, _forward)

    crashes = 0
    while not stopping["flag"]:
        started = time.time()
        child["p"] = subprocess.Popen([sys.executable, os.path.abspath(__file__)], env={**os.environ, "BOT_SUPERVISED": "1"})
        rc = child["p"].wait()
        if stopping["flag"] or rc == 0:
            return rc
        crashes = crashes + 1 if time.time() - started < 120 else 1  # عاش أكتر من دقيقتين = مش لفة كراش
        delay = min(5 * crashes, 60)
        print(f"[supervisor] البوت وقع (exit={rc}). إعادة تشغيل بعد {delay}ث (مرة {crashes})", flush=True)
        time.sleep(delay)
    return 0


if __name__ == "__main__":
    supervise = os.environ.get("SUPERVISE", "true").strip().lower() not in ("0", "false", "off", "no")
    if supervise and os.environ.get("BOT_SUPERVISED") != "1":
        sys.exit(_supervise())
    _run_bot()
