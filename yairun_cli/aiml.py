import os

import aiml


class AIMLManager:
    """
    Manages discovery, loading, and querying of AIML files from designated directories
    (e.g. .agents/aiml) using the aiml package without storing cache as a brain file.
    """

    def __init__(
        self,
        workspace_root: str | None = None,
        aiml_dirs: list[str] | None = None,
    ):
        self.workspace_root = os.path.abspath(workspace_root or os.getcwd())
        self.aiml_dirs = aiml_dirs or [".agents/aiml", "aiml"]
        self.kernel = aiml.Kernel()
        self.loaded_files: list[str] = []
        self.reload()

    def reload(self) -> list[str]:
        """
        Discovers and learns all .aiml files from disk across designated AIML directories.
        """
        self.kernel = aiml.Kernel()
        self.loaded_files.clear()

        for d in self.aiml_dirs:
            abs_dir = os.path.normpath(os.path.join(self.workspace_root, d))
            if not os.path.exists(abs_dir) or not os.path.isdir(abs_dir):
                continue

            try:
                for entry in sorted(os.listdir(abs_dir)):
                    entry_path = os.path.join(abs_dir, entry)
                    if os.path.isfile(entry_path) and entry.endswith(".aiml"):
                        try:
                            self.kernel.learn(entry_path)
                            self.loaded_files.append(
                                os.path.relpath(entry_path, self.workspace_root)
                            )
                        except Exception:
                            pass
            except Exception:
                pass

        return self.loaded_files

    def respond(self, user_input: str) -> str:
        """
        Processes user input through the AIML kernel and returns the response string,
        or an empty string if no exact response/match is found.
        """
        if not user_input:
            return ""
        try:
            response = self.kernel.respond(user_input)
            return response if response else ""
        except Exception:
            return ""
