"""Every test runs in a throwaway FT_HOME with the example people list, dry-run mail and auto mode."""
import os
import pathlib
import shutil
import tempfile

HOME = pathlib.Path(tempfile.mkdtemp(prefix="ft-test-"))
os.environ["FT_HOME"] = str(HOME)
shutil.copytree(pathlib.Path(__file__).resolve().parent.parent / "brain", HOME / "brain")
(HOME / "config.toml").write_text('[owner]\nname = "Asha Mehta"\nemail = "you@yourcompany.com"\n'
                                  '[mail]\nmode = "auto"\nbackend = "dry-run"\n')
