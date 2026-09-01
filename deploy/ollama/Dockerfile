# Ollama with the models already inside it.
#
# The published tutorial pulls the model at container start behind a long
# startup probe. That is the simplest thing to write and the wrong thing to
# keep: this service scales to zero, so every scale-from-zero would download
# gigabytes again, on a budget where the whole point of scaling to zero is not
# paying for idle. Baking the weights into a layer trades image size - stored
# once and cheap - for a cold start that only loads from local disk.
#
# Which models are baked is a build argument, because this platform needs both
# and they cost very differently to serve:
#
#   bge-m3      embeddings, for the regulatory corpus and its retrieval. The
#               corpus is bound to whichever model produced its vectors and
#               cannot be re-pointed without re-ingesting, so this one is a
#               commitment rather than a setting. Small, and workable on CPU.
#
#   gemma3:4b   generation, for the RAG answer layer and the article sweep. The
#               sweep declares Capability.JSON_OUTPUT and screens every article
#               in the corpus, so this is the demanding half - and on CPU it is
#               slow enough to be unusable. It belongs on a GPU service.
#
# Build the embedding-only image with the default. Build the GPU image with:
#   --build-arg MODELS="bge-m3 gemma3:4b"
ARG MODELS="bge-m3"

FROM ollama/ollama:latest
ARG MODELS

# `ollama pull` needs the server up, so it is started, used, and stopped inside
# the one layer. Without the wait the pull races the server's socket and fails
# with a connection error that reads like a network problem.
RUN /bin/ollama serve & \
    for i in $(seq 1 30); do /bin/ollama list >/dev/null 2>&1 && break; sleep 1; done; \
    for model in ${MODELS}; do /bin/ollama pull "$model"; done; \
    pkill -f 'ollama serve'

# OLLAMA_HOST binds the server to the injected port; the image's default of
# 127.0.0.1:11434 accepts nothing from outside the container.
#
# KEEP_ALIVE=-1 holds a loaded model in memory for the life of the instance.
# The instance still scales to zero when idle - this only stops the model being
# unloaded and reloaded between requests within one instance's life.
#
# NUM_PARALLEL must equal the platform's concurrency setting. Set higher and
# requests queue inside Ollama where the platform cannot see them; set lower
# and the instance is underused while the platform believes it is busy.
ENV OLLAMA_HOST=0.0.0.0:8080 \
    OLLAMA_KEEP_ALIVE=-1 \
    OLLAMA_NUM_PARALLEL=4

EXPOSE 8080
ENTRYPOINT []
CMD ["/bin/ollama", "serve"]
