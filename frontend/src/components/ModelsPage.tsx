import { useEffect, useState } from 'react'
import {
  chooseModelProfile,
  readModelProfiles,
  type ModelProfile,
  type ModelProfiles,
} from '../lib/api'
import { StateNotice } from './StateNotice'

/**
 * Which models the platform is answering on, and moving it between them.
 *
 * Every figure in this product is computed in Python; what a model does is
 * read, classify and explain. So where the models run is a deployment choice
 * rather than an audit one - and it was a deployment choice in the literal
 * sense, settled by a redeploy, which is why this page exists.
 *
 * What it shows is resolved and not restated. The distinction is the whole
 * value of the page: this platform was configured for one model and served a
 * different one for weeks, because a constant further down the resolution
 * order outranked the setting, and every screen that read the configuration
 * back agreed with itself the entire time. These names come from asking the
 * service what each role would actually be served by.
 *
 * The roles are listed rather than summarised. "The models" is not one thing -
 * reading a register, classifying a line, proposing an explanation and arguing
 * against one are priced and chosen separately, and a page that said "Claude"
 * would hide the only part worth looking at.
 */

/** Role keys arrive as the settings name them: AUDIT_REASONING_MODEL. */
function roleLabel(key: string): string {
  const words = key.replace(/_MODEL$/, '').toLowerCase().replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** The deployment's own configuration, offered under a name of its own. */
const CONFIGURED = '\u0000configured'

function Roles({ resolves, compare }: { resolves: Record<string, string>; compare?: Record<string, string> }) {
  const keys = Object.keys(resolves).sort()
  if (keys.length === 0) return null
  return (
    <dl className="mt-3 grid gap-x-6 gap-y-1.5 sm:grid-cols-2">
      {keys.map((key) => {
        const moved = compare ? compare[key] !== resolves[key] : false
        return (
          <div key={key} className="flex items-baseline justify-between gap-3 text-sm">
            <dt className="text-slate-600">{roleLabel(key)}</dt>
            <dd
              className={`font-mono text-xs ${moved ? 'font-semibold text-amber-700' : 'text-slate-800'}`}
            >
              {resolves[key]}
            </dd>
          </div>
        )
      })}
    </dl>
  )
}

export function ModelsPage() {
  const [state, setState] = useState<ModelProfiles | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  useEffect(() => {
    // Cancelled rather than ignored: the page can be left while the read is in
    // flight, and setting state on a gone component is the warning nobody acts
    // on until it is one of twenty.
    let cancelled = false
    readModelProfiles()
      .then((answer) => {
        if (!cancelled) setState(answer)
      })
      .catch((cause: unknown) => {
        if (cancelled) return
        setError(cause instanceof Error ? cause.message : 'Could not read which models are answering.')
      })
    return () => {
      cancelled = true
    }
  }, [])

  const switchTo = async (name: string | null) => {
    setBusy(name ?? CONFIGURED)
    try {
      setState(await chooseModelProfile(name))
      setError(null)
    } catch (cause) {
      // Named rather than swallowed: the refusal that matters here is a profile
      // the deployment no longer offers, and it says which ones it does.
      setError(cause instanceof Error ? cause.message : 'That could not be set.')
    } finally {
      setBusy(null)
    }
  }

  if (error && !state) {
    return <StateNotice tone="error" title="The models could not be read" message={error} />
  }
  if (!state) {
    return <StateNotice tone="loading" title="Reading which models are answering" message="One moment." />
  }

  // The deployment's own models, under whatever name it gave them. Where it
  // named them, this screen's generic row for the same thing is dropped: two
  // rows that resolve identically and do the same thing on click is a choice
  // nobody can read, and the named one is better - it is what was asked for,
  // and the wording belongs to the deployment rather than to this file.
  const named = state.offered.some((profile) => profile.isTheConfiguredOne)

  const options: Array<{
    key: string
    name: string | null
    label: string
    resolves: Record<string, string>
    embedsWith: string
  }> = [
    ...(named
      ? []
      : [
          {
            key: CONFIGURED,
            name: null,
            label: 'As this deployment is configured',
            resolves: state.configured,
            embedsWith: '',
          },
        ]),
    ...state.offered.map((profile: ModelProfile) => ({
      key: profile.name,
      name: profile.name,
      label: profile.name,
      resolves: profile.resolves,
      embedsWith: profile.embedsWith,
    })),
  ]

  return (
    <div className="mx-auto max-w-4xl px-6 py-8">
      <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">Models</p>
      <h1 className="mt-1 text-2xl font-semibold text-slate-900">What is answering</h1>
      <p className="mt-2 max-w-2xl text-sm text-slate-600">
        Every figure this platform reports is computed from the files; a model reads, classifies and
        explains. Which models do that is set here, and a round in progress finishes on the ones it
        started with.
      </p>

      {error ? (
        <div className="mt-4">
          <StateNotice tone="error" title="That could not be set" message={error} />
        </div>
      ) : null}

      <section className="mt-6 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold text-slate-900">Answering now</h2>
        <p className="mt-1 text-xs text-slate-500">
          Asked of the service rather than read from configuration, so this is what a round would
          actually call.
        </p>
        <Roles resolves={state.serving} />

        {/* Retrieval is the half that fails without saying so. A query embedded
            under a model nothing was produced by matches nothing: no passages,
            no error, every component healthy. So the model and its coverage are
            stated, not implied. */}
        <div className="mt-4 border-t border-slate-100 pt-3">
          <div className="flex items-baseline justify-between gap-3 text-sm">
            <span className="text-slate-600">Retrieval</span>
            <span className="font-mono text-xs text-slate-800">{state.retrieval.model}</span>
          </div>
          <p
            className={`mt-1 text-xs ${
              state.retrieval.complete ? 'text-slate-500' : 'font-medium text-amber-700'
            }`}
          >
            {state.retrieval.chunks === 0
              ? 'No corpus is loaded, so there is nothing to search either way.'
              : `${state.retrieval.embedded.toLocaleString()} of ${state.retrieval.chunks.toLocaleString()} passages embedded under this model.`}
          </p>
          {state.retrievalFellBack ? (
            <p className="mt-1 text-xs font-medium text-amber-700">
              The models you chose produce their own vectors, and the corpus has none under that
              name yet — so retrieval is still reading the ones it has. Embed the corpus here to
              move it; nothing is replaced, and switching back needs nothing.
            </p>
          ) : null}
        </div>
      </section>

      {options.length > 1 ? (
        <section className="mt-6">
          <h2 className="text-sm font-semibold text-slate-900">Offered</h2>
          <div className="mt-3 space-y-3">
            {options.map((option) => {
              const active = state.chosen === option.name
              return (
                <div
                  key={option.key}
                  className={`rounded-xl border p-5 transition ${
                    active ? 'border-sidebar-active bg-slate-50' : 'border-slate-200 bg-white'
                  }`}
                >
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <p className="text-sm font-semibold text-slate-900">{option.label}</p>
                      {active ? (
                        <p className="mt-0.5 text-xs font-medium text-slate-600">Answering now</p>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      disabled={active || busy !== null}
                      onClick={() => void switchTo(option.name)}
                      className={`shrink-0 rounded-lg px-3 py-2 text-sm font-medium transition ${
                        active
                          ? 'cursor-default bg-slate-200 text-slate-500'
                          : 'bg-sidebar-active text-white hover:opacity-90 disabled:opacity-60'
                      }`}
                    >
                      {busy === option.key ? 'Switching…' : active ? 'In use' : 'Use these'}
                    </button>
                  </div>
                  <Roles resolves={option.resolves} compare={active ? undefined : state.serving} />
                  {option.embedsWith ? (
                    <p className="mt-2 border-t border-slate-100 pt-2 text-xs text-slate-500">
                      Retrieval:{' '}
                      <span className="font-mono text-slate-700">{option.embedsWith}</span>
                      {state.retrieval.byModel[option.embedsWith] ? null : (
                        <span className="text-amber-700">
                          {' '}
                          — no passages embedded under this model yet
                        </span>
                      )}
                    </p>
                  ) : null}
                </div>
              )
            })}
          </div>
        </section>
      ) : (
        <div className="mt-6">
          <StateNotice
            tone="empty"
            title="One set of models"
            message="This deployment offers nothing to switch to, so it answers on the models it is configured for."
          />
        </div>
      )}
    </div>
  )
}
