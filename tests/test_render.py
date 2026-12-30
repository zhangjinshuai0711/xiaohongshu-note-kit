"""Offline integration tests: python3 tests/test_render.py -v (Node 18+ and Chrome)."""
import os
from pathlib import Path
import shlex
import shutil
import signal
import struct
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = next((path for path in (MAC_CHROME, shutil.which("google-chrome"),
                                  shutil.which("chromium")) if path and os.access(path, os.X_OK)), None)


class RenderTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.pages = self.root / "测试 #50%?"
        self.pages.mkdir()
        self.launcher = self.root / "test-chrome"
        script = (ROOT / "render.sh").read_text()
        self.assertEqual(script.count(MAC_CHROME), 1)
        (self.root / "render.sh").write_text(script.replace(MAC_CHROME, str(self.launcher)))
        shutil.copy(ROOT / "render-batch.cjs", self.root)
        self.command = ["bash", "render.sh", self.pages.name]
        self.options = dict(cwd=self.root, env=dict(os.environ, TMPDIR=str(self.root)),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.pids = self.root / "pids"
        for source in sorted((ROOT / "templates").glob("*.html")):
            shutil.copy(source, self.pages)

    def launcher_script(self, body):
        self.launcher.write_text('#!/bin/bash\necho "$$" >> "$TMPDIR/pids"\n' + body + '\n')
        self.launcher.chmod(0o700)

    def chrome(self):
        if not CHROME:
            self.fail("Install Chrome or Chromium to exercise the real renderer")
        self.launcher_script("exec " + shlex.quote(CHROME) + """ --disable-background-networking \
            --disable-component-update --disable-sync '--host-resolver-rules=MAP * ~NOTFOUND' \
            --no-proxy-server "$@" """)

    def check_cleanup(self, count):
        pids = self.pids.read_text().splitlines() if self.pids.exists() else []
        self.assertEqual(len(pids), count)
        for pid in pids:
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid), 0)
        self.assertEqual(list(self.root.glob("xhs-render*")), [])
        self.assertEqual(list(self.pages.glob(".xhs-render-*")), [])

    def render(self, success=True):
        result = subprocess.run(self.command, timeout=45, **self.options)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("完成，共", result.stdout)
        return result

    def test_batch_matches_cli_and_preserves_order(self):
        self.chrome()
        shutil.copy(ROOT / "examples/01-cover.png", self.pages / "local.png")
        (self.pages / "04-计时 #50%?.html").write_text("""<!doctype html>
            <img src="local.png" width="200">
            <script>
            setTimeout(() => document.body.style.background = 'green', 2400);
            setTimeout(() => document.body.style.background = 'red', 3600);
            </script>""")
        expected = sorted(page.with_suffix(".png") for page in self.pages.glob("*.html"))
        first = self.render()
        self.assertEqual(first.stdout.splitlines(),
                         ["已生成 " + str(p.relative_to(self.root)) for p in expected] + ["完成，共 4 张。"])
        self.check_cleanup(1)
        images = [p.read_bytes() for p in expected]
        self.assertEqual(len(set(images)), 4)
        for p, data in zip(expected, images):
            self.assertEqual(struct.unpack(">II", data[16:24]), (1080, 1440))
            p.unlink()
        # Use the real single-page route for the cover, then compare the
        # other three pages via the fallback for an unsupported Node version.
        cover = self.root / "单页 #50%?"
        cover.mkdir()
        (self.pages / "01-cover.html").rename(cover / "01-cover.html")
        self.command[-1] = cover.name
        self.assertEqual(self.render().stdout.splitlines(),
                         [f"已生成 {cover.name}/01-cover.png", "完成，共 1 张。"])
        self.assertEqual((cover / "01-cover.png").read_bytes(), images[0])
        self.check_cleanup(2)

        self.command[-1] = self.pages.name
        (self.root / "node").write_text("#!/bin/bash\nexit 1\n")
        (self.root / "node").chmod(0o700)
        self.options["env"]["PATH"] = str(self.root) + ":" + self.options["env"]["PATH"]
        self.assertEqual(self.render().stdout.splitlines(),
                         first.stdout.splitlines()[1:-1] + ["完成，共 3 张。"])
        self.assertEqual(images[1:], [p.read_bytes() for p in expected[1:]])
        self.check_cleanup(5)

    def test_missing_input_keeps_old_image(self):
        self.chrome()
        missing = self.pages / "missing.html"
        old = missing.with_suffix(".png")
        old.write_bytes(b"old")
        self.command = ["node", "render-batch.cjs", self.launcher, missing, self.pages / "03-ending.html"]
        result = self.render(False)
        self.assertIn("missing.html", result.stderr)
        self.assertIn("ERR_FILE_NOT_FOUND", result.stderr)
        self.assertEqual(old.read_bytes(), b"old")
        self.assertFalse((self.pages / "03-ending.png").exists())
        self.check_cleanup(1)

    def test_empty_directory_then_single_page_without_output(self):
        self.launcher_script("exit 0")
        for page in self.pages.glob("*.html"):
            page.unlink()
        self.assertIn("没有 html", self.render(False).stdout)
        self.check_cleanup(0)
        (self.pages / "one.html").write_text("one")
        old = self.pages / "one.png"
        old.write_bytes(b"old")
        self.assertIn("one.html", self.render(False).stderr)
        self.assertEqual(old.read_bytes(), b"old")
        self.check_cleanup(1)

    def test_failed_second_write_stops_batch(self):
        self.chrome()
        (self.pages / "02-content.png").mkdir()
        result = self.render(False)
        self.assertIn("01-cover.png", result.stdout)
        self.assertIn("02-content.html", result.stderr)
        self.assertFalse((self.pages / "03-ending.png").exists())
        self.check_cleanup(1)

    def test_browser_crash_does_not_retry(self):
        self.launcher_script("exit 42")
        self.assertIn("01-cover.html", self.render(False).stderr)
        self.assertFalse(list(self.pages.glob("*.png")))
        self.check_cleanup(1)

    def test_interrupt_with_open_descendant_pipe(self):
        self.launcher_script("""sleep 12 &
echo $! >> "$TMPDIR/pids"
touch "$TMPDIR/ready"
wait""")
        self.interrupt(2)

    def test_waits_for_helper_that_closed_pipes(self):
        self.launcher_script("""for arg in "$@"; do
  case "$arg" in --user-data-dir=*) profile="${arg#*=}" ;; esac
done
(
  trap '' TERM
  touch "$TMPDIR/ready"
  sleep 0.25
  mkdir -p "$profile/late"
) 3>&- 4>&- &
echo $! >> "$TMPDIR/pids"
wait""")
        self.interrupt(2)

    def test_interrupt_stuck_browser(self):
        # Shorten only this fixture's grace period. The real process must
        # still ignore SIGTERM and be killed by the renderer's SIGKILL.
        batch = self.root / "render-batch.cjs"
        script = batch.read_text()
        self.assertIn("const killGraceMs = 3000;", script)
        batch.write_text(script.replace("const killGraceMs = 3000;", "const killGraceMs = 100;"))
        self.launcher_script("""trap '' TERM
touch "$TMPDIR/ready"
exec sleep 60""")
        self.interrupt(1)

    def interrupt(self, count):
        with subprocess.Popen(self.command, **self.options) as proc:
            for _ in range(200):
                if (self.root / "ready").exists() or proc.poll() is not None:
                    break
                time.sleep(.01)
            proc.send_signal(signal.SIGTERM)
            stdout, stderr = proc.communicate(timeout=8)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("SIGTERM", stderr)
            self.assertNotIn("完成，共", stdout)
        self.check_cleanup(count)


if __name__ == "__main__":
    unittest.main()
