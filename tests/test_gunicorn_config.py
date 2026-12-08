"""Check effective Gunicorn settings with the documented Render defaults."""
import ast
import os
import subprocess
import sys
import unittest


class GunicornConfigTests(unittest.TestCase):
    def test_existing_render_start_command(self):
        env = dict(os.environ)
        env.update(PORT="10000", WEB_CONCURRENCY="1",
                   GUNICORN_CMD_ARGS="--preload --access-logfile - --bind=0.0.0.0:10000")
        # The QA launcher supplies dummy credentials. This command only resolves config.
        proc = subprocess.run(
            [sys.executable, "-m", "gunicorn", "--print-config", "webhook_app:app"],
            env=env, capture_output=True, text=True, timeout=25,
        )
        self.assertEqual(proc.returncode, 0, "Gunicorn configuration check failed")
        settings = {}
        for line in proc.stdout.splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() in {"workers", "threads", "timeout", "worker_class", "bind"}:
                settings[key.strip()] = value.strip()
        self.assertEqual(settings.get("workers"), "1")
        self.assertEqual(settings.get("threads"), "1")
        self.assertEqual(settings.get("timeout"), "120")
        self.assertEqual(settings.get("worker_class"), "sync")
        self.assertEqual(ast.literal_eval(settings["bind"]), ["0.0.0.0:10000"])
