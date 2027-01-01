"""Use the configured local Chrome and Puppeteer paths for the optional browser checks."""
import os
from pathlib import Path


def browser_env(case):
    env = os.environ.copy()
    chrome = env.setdefault("CHROME", "/usr/local/bin/google-chrome")
    modules = env.setdefault("NODE_PATH", "/tmp/qa-browser/node_modules")
    if not Path(chrome).is_file() or not any((Path(p) / "puppeteer-core").is_dir()
                                            for p in modules.split(os.pathsep) if p):
        case.skipTest("Chrome or puppeteer-core is not available")
    return env
