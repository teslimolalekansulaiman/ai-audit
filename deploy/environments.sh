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
  stable)
    # The deployment the team has the link to. Its name is unchanged from
    # before there were two of them, so the URL people already hold keeps
    # working - renaming a Cloud Run service does not move its URL, it
    # abandons it.
    #
    # staging rather than main, because staging is where this work has
    # actually been happening and pointing the live deployment at a branch
    # nobody pushes to would have made stable the stale one. The cost is that
    # staging stops being a scratch branch: it is now the branch the team is
    # looking at, and reaching it is a deliberate merge from dev.
    BRANCH=staging
    SERVICE=eaudit-app
    DB_NAME=audit
    DB_USER=audit
    DB_SECRET=eaudit-database-url
    MIGRATE_JOB=eaudit-migrate
    SEED_JOB=eaudit-seed
    MAX_INSTANCES=3
    # The sidecar. Stable moves when dev has shown the gateway holds up.
    # The sidecar speaks the OpenAI protocol, so this is what it has always
    # been - named now because dev is no longer the same, and a target left
    # to a default is a target nobody chose.
    # Nothing to offer: this environment already runs on the sidecar, so a
    # choice between it and itself is not one.
    # What the sidecar image holds. This environment serves generation and
    # embeddings from it, so it holds both.
    SIDECAR_MODELS="bge-m3 gemma3:4b"
    LOCAL_MODELS=""
    LOCAL_GENERATION_MODEL=""
    LOCAL_CAPABILITIES=""
    LOCAL_MAX_CONCURRENCY=0
    LOCAL_EMBEDDING_MODEL=""
    LOCAL_EMBEDDING_BATCH_SIZE=64
    LOCAL_EMBEDDING_CONCURRENCY=1
    LOCAL_PROFILE_NAME=""
    HOSTED_PROFILE_NAME=""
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
    # 2 and 2Gi beside the sidecar's 4 and 10Gi: an instance of 6 and 12.
    APP_CPU=2
    APP_MEMORY=2Gi
    ;;
  dev)
    # Where work goes to be looked at, and what the push trigger watches. A
    # fixed name and not "whichever branch I am on": a Cloud Build trigger
    # fires on a branch pattern, so a per-task branch cannot be the thing that
    # deploys automatically.
    #
    # One instance at most: it exists to be tried, not to serve a room, and a
    # runaway here should not take three instances' worth of CPU alongside
    # stable on a shared database instance.
    BRANCH=dev
    SERVICE=eaudit-dev
    DB_NAME=audit_dev
    DB_USER=audit_dev
    DB_SECRET=eaudit-dev-database-url
    MIGRATE_JOB=eaudit-dev-migrate
    SEED_JOB=eaudit-dev-seed
    MAX_INSTANCES=1
    # Generation on Anthropic's own API; embeddings on Google's, because
    # Anthropic serves no embedding endpoint and a corpus is bound to the model
    # that produced its vectors. Two providers, one role each, and neither of
    # them known to anything above the adapter layer.
    #
    # It was the corporate gateway - one OpenAI-shaped host fronting gpt-5,
    # claude-sonnet-4-6 and gemini-embedding-2 together - until its credit ran
    # out and every role failed at once. That is the argument for naming the
    # target per environment rather than assuming one: the move is this block
    # and the renderer's endpoint fragment, not a change to any agent.
    LLM_TARGET=anthropic
    # The models served beside the application, offered as a second choice.
    # Both endpoints are configured at once and the choice is a row in a
    # table, so moving between them is immediate rather than a deploy.
    #
    # It costs something whether or not anybody picks it: the sidecar's image
    # carries the weights, and its memory is reserved on every revision. That
    # is the price of the switch being instant.
    #
    # gemma3:4b on four CPUs is the model this image already holds. A round on
    # it is a different order of magnitude from the hosted models - this
    # deployment allows 480 seconds for a single call for exactly that reason -
    # so this is for showing the platform runs without a gateway, and for a
    # trial where nothing may leave the deployment. It is not the setting to
    # audit on.
    # Only what this environment offers: generation is hosted, so the image
    # carries the local profile's two and not the one stable runs on.
    SIDECAR_MODELS="bge-m3 qwen3:4b"
    LOCAL_MODELS=true
    # Qwen for the Arabic. The register descriptions this classifies are
    # Arabic, and that is eighty per cent of a sweep's calls - so the model
    # that reads them well at four billion parameters is worth more here than
    # a larger one that reads them adequately and takes twice as long.
    #
    # Four billion and not more, deliberately. Inference here is on two of
    # this service's four CPUs, and a slow enough model does not merely make a
    # round long: the requests queue, the eight the service can hold fill up,
    # and Cloud Run answers everything else with "Rate exceeded" until they
    # drain. Size is a availability question on this deployment, not only a
    # quality one.
    LOCAL_GENERATION_MODEL=qwen3:4b
    # Narrower than the hosted set, and deliberately so. A small model does not
    # do what the hosted ones do, and a capability declared against one that
    # cannot is an error on every call rather than a quieter answer:
    # reasoning_controls and tool_calling are both left off.
    LOCAL_CAPABILITIES=json_output
    # One, because the sidecar serves one at a time - OLLAMA_NUM_PARALLEL is 1
    # and it holds two of this service's four CPUs. It is a ceiling on what the
    # endpoint will take, not a replacement for the numbers the work reasoned
    # about: each place that runs calls in parallel keeps its own, and this
    # lowers them where the endpoint is narrower.
    LOCAL_MAX_CONCURRENCY=1
    # Retrieval moves with generation, so that choosing the local models means
    # the whole round runs here. bge-m3 is already in the sidecar's image, and
    # it is what the stable environment's corpus was built with.
    #
    # The corpus on this deployment was embedded by the hosted model, so until
    # it is embedded again under this name there is nothing here to search.
    # That is not an error and does not stop the switch: retrieval stays where
    # the vectors are and the screen says so, and POST /api/rag/embed fills
    # this one in beside the other rather than replacing it.
    LOCAL_EMBEDDING_MODEL=bge-m3
    # The sidecar's numbers, not the gateway's, and they are not preferences.
    # The gateway returns exactly one vector however many texts are sent, so it
    # is given one at a time and sixteen at once; the sidecar returns one per
    # input, so it takes them in sixty-fours and one call at a time.
    LOCAL_EMBEDDING_BATCH_SIZE=64
    LOCAL_EMBEDDING_CONCURRENCY=1
    # What the screen calls each of them. Named here because a provider's name
    # written into the application is the one thing the adapter layer exists to
    # keep out of it.
    LOCAL_PROFILE_NAME="On this deployment"
    HOSTED_PROFILE_NAME=Hosted
    # Blank deliberately. The SDK reaches Anthropic without a base URL, and the
    # setting that would override it is ANTHROPIC_GATEWAY_URL - which exists
    # only for routing through a gateway, and this no longer does.
    LLM_BASE_URL=""
    LLM_SECRET=eaudit-anthropic-api-key
    # The counterpart to the gpt-5 it replaces. This serves AUDIT_REASONING,
    # RAG_GENERATION and REPORT_GENERATION - the reasoning that produces
    # findings an auditor signs - because the three role variables below are
    # blank and follow it. claude-sonnet-5-5 is half the price and is the lever
    # to pull if the bill is what matters, at a cost in the findings.
    GENERATION_MODEL=claude-opus-5-5
    # Not optional against a reasoning model, and the reason is worth stating.
    # Reasoning tokens are spent from the same budget as the answer, so a
    # ceiling that looks generous for a reply can be consumed entirely before
    # a single visible token is written. The call then returns HTTP 200,
    # finish_reason "length", and an empty string - which this platform reads
    # as a model that would not answer, and reports as "I could not reach a
    # model". A configuration problem wearing the costume of an outage.
    #
    # Back to 8000, having been 3000 for about ninety minutes and measured
    # there. At 3000 the reasoning-heavy agents spent the whole budget thinking
    # and wrote nothing: 41 calls returned finish_reason "length" with zero
    # characters - 22% of the corpus sweep, 26% of flag hypotheses - while
    # reporting no error at all. The gateway answered 200 and billed for every
    # one of them.
    #
    # That is what this setting does on a reasoning model: it is not "how long
    # may the answer be", it is that plus "how long may the model think", and
    # the thinking is spent first. Lowering it does not shorten answers, it
    # removes them, and the platform reads an empty string as a model that
    # would not answer in the shape it was asked for.
    #
    # It was lowered as a latency throttle, when eleven flag hypotheses ran one
    # after another and a hundred seconds each made a round eighteen minutes.
    # They no longer do - the enrichment runs them at once and the coordinator
    # works its questions at once - so the per-call cost now sets the round's
    # length rather than a multiple of it, and the room is cheap again.
    #
    # The floor is real and has been met twice now: at 400 the model returned
    # an empty string, and at 3000 it did so 41 times. The symptom is visible
    # on /llm/usage as truncated and empty_answers, which are the same number
    # when this is what is happening.
    #
    # The better fix is to direct the thinking rather than pay for room to do
    # it in - see CAPABILITIES and REASONING_EFFORT above, which are built and
    # deliberately off until a model that takes such direction is configured.
    MAX_OUTPUT_TOKENS=8000
    # reasoning_controls is on, and the condition this was waiting for is the
    # reason. It was off because "the adapter does not drop what a model cannot
    # use", and against a gateway fronting several vendors that was right: one
    # model refusing the direction turned every call into an error. Every role
    # here is now a Claude model and all of them take effort, so the capability
    # describes what is deployed rather than hoping.
    #
    # REASONING_EFFORT stays blank on purpose. It applies to every role at
    # once, and the roles are not alike: DEFAULT_EFFORT in app/llm/roles.py
    # asks for low on reading, classification, drafting and the chat, and
    # leaves the roles that produce findings at the model's own default. An
    # effort named here would flatten that distinction for all seven.
    #
    # tool_calling is a different matter and is on: it is what lets the case
    # chat measure a population or read a provision before answering, the model
    # here supports it, and the adapter translates the calls both ways. Unlike
    # reasoning_controls, a model that refuses it does not turn every call into
    # an error - the chat drops the tools, answers anyway, and records that it
    # could not look anything up.
    # temperature is gone, and its absence is the point. Current Anthropic
    # models reject the parameter outright - a 400, not a lower-quality
    # answer - so declaring it would fail every call rather than tune one.
    # No agent asks for a temperature, and the service drops an undeclared
    # one and records the omission in the trace, so removing it costs
    # nothing and is visible where it happens.
    CAPABILITIES=json_output,document_understanding,tool_calling,reasoning_controls
    REASONING_EFFORT=""
    # A model per role, and blank means "whichever LLM_DEFAULT_MODEL is".
    #
    # The roles exist so a deployment can put a cheaper or longer-context model
    # on the work that reads and keep its strongest on the reasoning that
    # produces findings. For a long time nothing took that up, and it turned
    # out nothing could: the per-role variables were read by the settings and
    # never reached the service, so setting one computed a value and threw it
    # away. The roles that are set below are only settable since that fix.
    #
    # Named here even while empty, because a variable passed empty replaces a
    # build's default rather than falling back to it - so the blank has to be
    # deliberate and visible rather than absent.
    REASONING_MODEL=""
    # Reading, not reasoning. Six agents run on this role and three of them sit
    # on a round's critical path: business_profile at 44.8s is the whole of the
    # profile phase, description_sweep at 32.4s is the whole of the descriptions
    # phase, and evidence_reviewer runs inside the question chain behind the
    # hypothesis. Each one extracts, classifies or reads back what a document
    # says - and each was paying a reasoning model's thinking budget to do it.
    #
    # Same model already serving CLASSIFY_MODEL and DRAFTING_MODEL below, where
    # it has been measured at no truncations across the sample. Which is the
    # only reason a name appears here: it is a model this gateway is known to
    # serve, not one inferred from the one already configured.
    #
    # What to watch, and it is the same failure as the classifier's: a lighter
    # model on a reading task does not error when it is out of its depth, it
    # reads wrong. The profile is cross-checked against the register by
    # business_divergence, which still reasons; the sweep reports its own
    # unclassified proportion. Both of those are the instruments for this
    # change, and a rise in either is the signal to put this back to "".
    READING_MODEL=claude-sonnet-4-6
    RAG_MODEL=""
    REPORT_MODEL=""
    # The lightest model the gateway serves. It invents a fictitious taxpayer
    # for the new-case form and nothing else: no taxpayer data reaches it,
    # nothing it returns is relied on, and every field it produces is editable
    # in the form before a case exists. It needs to return a JSON object and
    # that is the whole requirement.
    #
    # A name the gateway is known to serve, rather than one guessed at from the
    # model already configured. If the form ever reports that the model could
    # not be reached, this is the line to change, and what the gateway serves
    # settles it:
    #   curl -s "$LLM_BASE_URL/v1/models" -H "Authorization: Bearer $KEY"
    #
    # One thing to know before anyone sets LLM_TEMPERATURE. Nothing sets one
    # today, which is why a Claude model is safe on this role at all: those
    # models reject a sampling temperature outright, and a call carrying one
    # returns 400. The capability list declares `temperature` so the setting
    # could be used without a redeploy - so the day somebody uses it, this role
    # needs its temperature dropped or its model changed, and the symptom will
    # be every draft failing at once while the rest of the platform is fine.
    # The largest phase of a round by call count: register lines against a
    # provision's own criteria, forty at a time, amounts stripped before they
    # are sent. Measured at 76 calls averaging nineteen seconds on the
    # reasoning model - most of that spent thinking about a line that says
    # "stationery" - which is four minutes of an eight-minute round.
    #
    # The model returns labels and nothing else. Every figure that follows is
    # summed in Python from the rows it named, so a wrong label shows up as a
    # wrong population rather than a wrong number, and the rule reports how
    # much of the register it could not classify. That is what makes a faster
    # model a reasonable trade here and not on the agents that reason.
    #
    # Watch the unclassified proportion after changing this. A cheap model
    # failing on Arabic descriptions does not error - it mislabels, quietly,
    # which is the failure rule 1 exists for.
    #
    # Taken up: this is the lightest model the platform is pointed at, on the
    # stage that is eighty per cent of a sweep's calls and the largest phase of
    # a round. The trade above is the whole argument for it - labels, amounts
    # stripped, the arithmetic done in Python from the rows it named, and the
    # unclassified proportion reported rather than hidden.
    #
    # The signal to put it back is in that proportion, or in a pile on the
    # readings desk that an auditor keeps having to correct. Neither shows up
    # as an error.
    CLASSIFY_MODEL=claude-haiku-5-5
    # A fictitious taxpayer on a form, editable before a case exists. The role
    # was separated out to say exactly this: worth the cheapest thing that
    # returns JSON, and nothing here is relied on by anybody.
    DRAFTING_MODEL=claude-haiku-5-5
    # The auditor's own questions about a case, answered while they wait.
    #
    # The one place in this platform where latency is felt rather than waited
    # out: a round is minutes an auditor walks away from, and a question is
    # minutes they spend watching. It was on the reasoning role, which is the
    # hypothesis calls' role - the same budget, and on a reasoning model the
    # budget is the thinking allowance spent before a word is written. A
    # one-line question about a figure was getting an audit hypothesis's worth
    # of deliberation.
    #
    # Safe to put a faster model on here in a way it is not elsewhere, and the
    # reason is structural rather than a judgement about the model. The
    # arithmetic is recomputed in Python before the model is asked anything,
    # and four guards run over what comes back: a figure not in the case, a
    # figure described as something it is not, a citation resolving to
    # nothing, an article number nobody retrieved. Each of those is caught and
    # the answer is asked for again.
    #
    # Watch the guard-failure rate, not the speed. A model that trips a guard
    # costs two calls and gains nothing, and the guards already report what
    # they caught.
    CHAT_MODEL=claude-sonnet-4-6
    # Proposing explanations for a flag, split out of AUDIT_REASONING so the
    # two halves of the reasoning can be priced apart. It is given a computed
    # summary and never a register, and its output is stored apart from every
    # measured value, so a weaker proposal is a weaker explanation and never a
    # wrong figure.
    HYPOTHESIS_MODEL=claude-sonnet-5-5
    # Arguing that a hypothesis is wrong, from the claim and the evidence alone.
    #
    # The lightest model here, and the one place in this file where that choice
    # is not self-correcting. A thin challenge does not error and does not look
    # thin: it reads exactly like a hypothesis that survived scrutiny, so this
    # setting can make the findings read better while making them worse.
    #
    # Watch how often a hypothesis comes through unchallenged, and read a few
    # challenges rather than counting them. If they stop biting, this is the
    # line to put back - claude-sonnet-5-5 beside the hypothesis it argues with.
    CHALLENGE_MODEL=claude-haiku-5-5
    # Putting the email an auditor is writing into Arabic, under the original,
    # while they watch the box. Nothing about an audit is judged here and
    # nothing is counted: the answer is their own letter in another language,
    # so it is worth the quickest model the gateway serves rather than the one
    # that reasons.
    #
    # What makes that safe is checked in Python, not hoped for: every figure in
    # the email has to come back exactly as written, and a translation that
    # loses or changes one is refused with the figures named rather than put in
    # the box. A rise in those refusals is the signal to give it a stronger
    # model.
    TRANSLATE_MODEL=claude-haiku-5-5
    # Embeddings on the same gateway, which leaves nothing served locally and
    # so leaves no sidecar: 2 CPU and 2 GiB instead of 6 and 12, an image
    # without gigabytes of weights in it, a build of minutes instead of tens
    # of minutes, and no cold start spent loading a model.
    #
    # The cost is a re-ingestion. A corpus is bound to whichever model
    # produced its vectors, so the bge-m3 embeddings do not convert - they
    # stop being readable. Delete the versions and load the documents again.
    # Google's OpenAI-compatible surface, because the corpus was embedded by
    # gemini-embedding-2 and the model name is part of the retrieval key: a
    # vector is found only by a query embedded under the same name, so keeping
    # the name is what makes this a credential change rather than a
    # re-ingestion. LiteLLM appends /embeddings to this, so it carries the
    # OpenAI-compatible prefix and no further path.
    #
    # This one value could not be verified from the build: it is the only line
    # here that has never been called. If embeddings come back unreachable,
    # this is the line to check first.
    EMBEDDING_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
    # Its own key, and not LLM_SECRET. They are different providers now, and
    # left to fall back the Google host would be sent the Anthropic key.
    EMBEDDING_SECRET=eaudit-gemini-api-key
    EMBEDDING_MODEL=gemini-embedding-2
    # Blank, and not for want of trying: the gateway honours dimensions - 768,
    # 1536 and 3072 each come back at the size asked for - but LiteLLM will
    # not send the parameter. It matches the model name against OpenAI's
    # embedding models, does not recognise gemini-embedding-2, and concludes
    # the parameter is unsupported:
    #
    #   UnsupportedParamsError: Setting dimensions is not supported for
    #   OpenAI `text-embedding-3` and later models.
    #
    # The adapter sets drop_params = False on purpose, so this raises rather
    # than quietly sending the call without it - a vector coming back at a
    # width nobody chose is worse than a failed ingestion.
    #
    # So the corpus is embedded at the model's own 3072. What that costs is
    # one thing, and it is not retrieval quality: pgvector's approximate
    # indexes stop at 2000 dimensions, so this corpus can never be given one
    # without embedding it again. At two documents the exact scan is fast and
    # nothing needs an index; it is a constraint to remember before the corpus
    # grows, not a problem today.
    EMBEDDING_DIMENSIONS=""
    # One text per request, because that is all the gateway honours.
    # Sent 2, 8 or 64 it returns exactly one vector - embedding the first
    # input and discarding the rest, with HTTP 200 and a well-formed
    # body. Nothing in the response says so, and the corpus would have
    # ended up a sixty-fourth of its size looking perfectly ingested.
    #
    # And sixteen at once, because of what that costs. A few thousand
    # chunks at one round trip each runs past Cloud Run's request
    # timeout, and an ingestion that times out leaves nothing to resume.
    EMBEDDING_BATCH_SIZE=1
    EMBEDDING_CONCURRENCY=16
    # The instance dev had before the sidecar was removed, now all of it the
    # application's. Ingestion is where it is needed and ingestion is the
    # heaviest thing this container does: a long PDF parsed, sixteen embedding
    # requests in flight, and every chunk's 3072-float vector held until the
    # batch is written. On 2Gi the instance was killed and the request came
    # back 503, which reads as the service being down rather than as the work
    # being too big for the box it was given.
    APP_CPU=4
    APP_MEMORY=12Gi
    ;;
  *)
    echo "Unknown environment '${ENVIRONMENT}'. Known: stable, dev." >&2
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
