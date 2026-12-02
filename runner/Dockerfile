# Image of a Claude run (started by launcher.py as user 10000+id, read-only, see KONZEPT-AGENTEN.md 6a): the common
# base plus Claude Code. Claude Code is installed in a folder every user may read; a run's HOME is an empty folder in
# memory (launcher._claude_env) that holds no login, only a ticket (runner/tokens.py).
FROM agent-hub-base
ENV HOME=/opt/claude-install
# Pinned: a new Claude Code version is tried on a branch first (its options and output may change).
RUN mkdir -p "$HOME" && curl -fsSL https://claude.ai/install.sh | bash -s 2.1.319 \
 && chmod -R a+rX /opt/claude-install
ENV PATH="/opt/claude-install/.local/bin:${PATH}" \
    DISABLE_AUTOUPDATER=1
# The hub's tool loop for an AI that has only an API ("Weitere KI", runner/hubloop.py).
COPY hubloop.py /opt/hub/
