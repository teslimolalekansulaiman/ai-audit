# What distinguishes one deployment from another, and nothing else.
#
# Sourced by deploy.sh and new-environment.sh with ENVIRONMENT set. Everything
# not named here - the project, the region, the SQL instance, the runtime
# service account, the VPC - is identical across environments and is discovered
# at run time rather than written down, because a value written down in two
# places is a value that will disagree with itself.
#
# Adding a third environment is adding a block here.

case "${ENVIRONMENT}" in
  uat)
    # The only environment this copy of the repository declares, and the one
    # the deployment is accepted against.
    #
    # Every resource is named for it rather than carrying a name from an
    # earlier arrangement, so a deployment of this branch collides with
    # nothing already in the project and can be removed again by name.
    #
    # Everything it needs is served from inside the project: generation and
    # embeddings both come from the sidecar, so there is no gateway, no model
    # credential, and nothing a case contains leaves the deployment.
    #
    # The branch is this branch, so the guard in deploy.sh passes without
    # --branch. Deploying from anywhere else is then a deliberate act and
    # reads like one.
    BRANCH=uat
    SERVICE=eaudit-uat
    DB_NAME=audit_uat
    DB_USER=audit_uat
    DB_SECRET=eaudit-uat-database-url
    MIGRATE_JOB=eaudit-uat-migrate
    SEED_JOB=eaudit-uat-seed
    MAX_INSTANCES=3
    # The sidecar, which speaks the OpenAI protocol - named rather than left
    # to a default, because a target nobody chose is a target nobody checked.
    #
    # Nothing is offered beside it: this environment already runs on the
    # sidecar, so a choice between it and itself is not one.
    #
    # What the sidecar image holds. This environment serves generation and
    # embeddings from it, so it holds both.
    SIDECAR_MODELS="bge-m3 gemma3:4b"
    # Nothing is offered *locally* beside this: the deployment already runs on
    # the sidecar, so a choice between it and itself is not one. These stay
    # blank, and the gateway below is what the screen offers instead.
    LOCAL_MODELS=""
    LOCAL_GENERATION_MODEL=""
    LOCAL_CAPABILITIES=""
    LOCAL_MAX_CONCURRENCY=0
    LOCAL_EMBEDDING_MODEL=""
    LOCAL_EMBEDDING_BATCH_SIZE=64
    LOCAL_EMBEDDING_CONCURRENCY=1
    LOCAL_PROFILE_NAME=""
    # The name the configured models are offered under. On this environment the
    # configured models are the sidecar's, so "hosted" names the local ones -
    # the variable means "whatever this deployment is configured as", and it is
    # the empty overlay either way.
    HOSTED_PROFILE_NAME="On this deployment"

    # And the gateway, offered beside them as a second choice.
    #
    # It goes on the HUMAIN target rather than openai_compatible, and that is
    # the whole reason this works without touching the application. A profile
    # may move llm_target and the model; it may not move a target's base URL,
    # and it may never carry a credential. Both endpoints on one target would
    # therefore share one base URL and be indistinguishable. HUMAIN is a second
    # endpoint slot of its own - with HUMAIN_PROTOCOL=openai it builds the same
    # LiteLLM adapter openai_compatible does, so the gateway's OpenAI shape is
    # spoken by the same code.
    #
    # The key stays in the environment under HUMAIN_API_KEY, read from the
    # secret named here. Switching profile selects the endpoint; it never
    # selects a credential.
    REMOTE_PROFILE_NAME="Pulse"
    REMOTE_BASE_URL=https://pulse.deloitte.com
    REMOTE_SECRET=eaudit-pulse-api-key
    REMOTE_GENERATION_MODEL=claude-haiku-latest
    # No reasoning_controls: declared against a model that refuses a parameter,
    # a capability fails every call rather than tuning one. tool_calling is
    # declared because the gateway fronts models that honour it - watch a chat
    # answer's trail for "Could not look anything up" and take it out if not.
    REMOTE_CAPABILITIES=json_output,document_understanding,tool_calling
    # 16000 rather than 8000, for the reason the gateway environment found
    # before: a reasoning model spends its thinking from this allowance, and
    # 8000 left the investigator cut off mid-JSON on the longer questions.
    REMOTE_MAX_OUTPUT_TOKENS=16000
    # No ceiling. A gateway takes what the work asks for, where the sidecar
    # answers one at a time - and the ceiling is a property of the endpoint, so
    # it travels with the profile rather than being set once for both.
    REMOTE_MAX_CONCURRENCY=0
    LLM_TARGET=openai_compatible
    LLM_BASE_URL=""
    LLM_SECRET=""
    GENERATION_MODEL=gemma3:4b
    MAX_OUTPUT_TOKENS=""
    # What the operator declares the model can do. Named here rather than left
    # to the build's default because deploy.sh now passes it, and a variable
    # passed empty replaces a default rather than falling back to it.
    #
    # tool_calling is what lets the case chat look something up before it
    # answers - measure a population, read a provision - rather than answering
    # from a snapshot written before the question was read. Declared here
    # against gemma3:4b to find out whether it holds: a model that refuses the
    # request costs this deployment the looking and not the answer, because the
    # chat drops the tools and asks again, and records that it did. Watch a
    # chat answer's trail for "Could not look anything up"; that is the signal
    # to take it back out, or to put a larger model on GENERATION_MODEL.
    CAPABILITIES=json_output,document_understanding,temperature,tool_calling
    REASONING_EFFORT=""
    # A model per role, and blank means "whichever LLM_DEFAULT_MODEL is".
    #
    # The five roles exist so a deployment can put a cheaper or longer-context
    # model on reading and keep its strongest on the reasoning that produces
    # findings. Nothing took that up, and it turned out nothing could: the
    # per-role variables were read by the settings and never reached the
    # service, so setting one computed a value and threw it away.
    #
    # Named here even while empty, because a variable passed empty replaces a
    # build's default rather than falling back to it - so the blank has to be
    # deliberate and visible rather than absent.
    REASONING_MODEL=""
    READING_MODEL=""
    RAG_MODEL=""
    REPORT_MODEL=""
    # The lightest model the platform is pointed at. It invents a fictitious
    # taxpayer for the new-case form and nothing else: no taxpayer data reaches
    # it, nothing it returns is relied on, and every field it produces is
    # editable in the form before a case exists. It needs to return a JSON
    # object and that is the whole requirement.
    CLASSIFY_MODEL=""
    DRAFTING_MODEL=""
    CHAT_MODEL=""
    HYPOTHESIS_MODEL=""
    CHALLENGE_MODEL=""
    TRANSLATE_MODEL=""
    EMBEDDING_BASE_URL=""
    # Blank: the sidecar is localhost and needs no credential.
    EMBEDDING_SECRET=""
    EMBEDDING_MODEL=bge-m3
    EMBEDDING_DIMENSIONS=""
    # Ollama returns one vector per input for any batch, so neither of
    # these needs to move for the sidecar.
    EMBEDDING_BATCH_SIZE=64
    EMBEDDING_CONCURRENCY=1
    # 4 and 12Gi beside the sidecar's 4 and 10Gi: an instance of 8 and 22.
    #
    # Not 2 and 2Gi, which is what the application was left with when the
    # sidecar took the rest of the instance. Ingestion is the heaviest thing
    # this container does - a long PDF parsed, embedding requests in flight,
    # every chunk's vector held until the batch is written - and on 2Gi the
    # instance was killed and the request came back 503, which reads as the
    # service being down rather than as the work being too big for the box it
    # was given.
    #
    # Per-container CPU must be a fraction up to 1 or one of 1, 2, 4, 6, 8,
    # and the instance total is bound by the same list, so 4 beside the
    # sidecar's 4 is the next permitted step up from 2.
    APP_CPU=4
    APP_MEMORY=12Gi
    ;;
  *)
    echo "Unknown environment '${ENVIRONMENT}'. Known: uat." >&2
    exit 2
    ;;
esac

# Shared, and discovered rather than exported: a shell variable set in an
# earlier Cloud Shell session is gone after a reconnect, and an empty value
# passed to a build replaces the build's own default rather than falling back
# to it. That failure mode has cost enough time already.
REGION="${REGION:-me-central2}"
SQL_INSTANCE_NAME="${SQL_INSTANCE_NAME:-eaudit-db}"
NETWORK="${NETWORK:-eaudit-net}"
SUBNET="${SUBNET:-eaudit-subnet}"
REPO="${REPO:-eaudit}"

PROJECT="$(gcloud config get-value project 2>/dev/null)"
if [ -z "${PROJECT}" ] || [ "${PROJECT}" = "(unset)" ]; then
  echo "No project is set. Run: gcloud config set project PROJECT_ID" >&2
  exit 2
fi

RUN_SA="eaudit-run@${PROJECT}.iam.gserviceaccount.com"

# Absent and unreadable are not the same answer, and treating them alike is a
# security downgrade rather than a warning. A caller who cannot read service
# accounts - the GitHub Actions deployer, for one - saw "does not exist", and
# the deployment fell back to the default compute account, which carries
# project Editor. Quietly widening what the service runs as, because a lookup
# was refused.
#
# So a refusal keeps the configured account and says it could not check, and
# only a genuine absence falls back.
if ! _sa_error="$(gcloud iam service-accounts describe "${RUN_SA}" 2>&1 >/dev/null)"; then
  case "${_sa_error}" in
    *PERMISSION_DENIED*|*FORBIDDEN*|*forbidden*|*does\ not\ have*|*Permission*denied*)
      echo "NOTE: cannot read ${RUN_SA} from here, so it was not verified." >&2
      echo "      Using it as configured, which is the safe assumption." >&2
      ;;
    *)
      echo "WARNING: ${RUN_SA} does not exist; the service will run as the" >&2
      echo "         default compute account, which carries project Editor." >&2
      RUN_SA=""
      ;;
  esac
fi
unset _sa_error
