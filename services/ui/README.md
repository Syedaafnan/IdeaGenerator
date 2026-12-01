# M1 Web UI

React (Vite) single page app. It only talks to the gateway. Everything the student can do is here: sign up and log in, profile, Discover, live agent view, budget approval, Validate with questions, verdict card, challenge, what-if, history and compare.

## Screens

| Screen | What it shows |
|---|---|
| Log in, Sign up | email and password checks before the call, the server's reason on failure |
| Profile | goal, hours per week and weeks, skills, interests, compute. Every save is a new version |
| Discover | niche (optional) and count. Live steps from the agents, then ranked ideas with fit or verdict, evidence links, similar products, the debate, and the ideas that were dropped and why |
| Approval | when a step goes over budget the run states the cost and waits. Approve continues, Decline stops and spends nothing more |
| Validate | idea form (prefilled from Discover), optional cost limit, clarifying questions when asked, then the verdict card |
| Verdict card | verdict, score, confidence, STABLE or BORDERLINE, gates with reasons, six scores with evidence links, flips, what would change the verdict, "from cache" badge |
| INSUFFICIENT EVIDENCE | says what was missing (failed evidence gate, abstained dimensions, low confidence). It does not guess |
| Challenge | the student writes a claim about one score. A new run re-checks it against that score's evidence and the card updates |
| History, Compare | past runs with verdicts, two saved ideas side by side on six dimensions |

## Settings at runtime

`public/config.js` sets `window.APP_CONFIG = { apiBase: "/api" }`. It is loaded before the app and is never cached, so in Kubernetes a ConfigMap can replace it and the same image works everywhere. No address is baked into the build.

## Run

```
npm install
GATEWAY_URL=http://127.0.0.1:8000 npm run dev    # dev server, /api is proxied to the gateway
npm test                                          # 59 component tests (Vitest, Testing Library)
npm run build                                     # production files in dist/
```

## Docker

```
docker build -f services/ui/Dockerfile -t idea-ui:<sha> .
docker run -e GATEWAY_URL=http://gateway:8000 -p 8080:8080 idea-ui:<sha>
```

nginx (unprivileged, port 8080, uid 101) serves the build and proxies `/api/` to `GATEWAY_URL` with buffering off so progress streams. `/health` and `/ready` answer for the probes. It writes to `/tmp` and `/var/cache/nginx`, so mount an emptyDir there if the root filesystem is read only.

## Notes

- Progress is read with `fetch` and a stream reader, because the browser `EventSource` cannot send the Authorization header. The token is kept in `localStorage` and removed on a 401.
- The UI accepts both result shapes of Discover: ideas with evidence and debate from the idea generator, and ideas already validated by the orchestrator (they carry a verdict).
- The app has no router library. The page is kept in the URL hash.
- Accessibility: labelled forms, roles for alerts and status lines, focus outlines, light and dark colours, a table that scrolls on small screens.

## History and versions

When a validation finishes (also a challenge run) the Validate page calls `POST /api/runs/{id}/record` once. That saves the idea with its six scores as a new version and adds a row to History, so Compare has numbers. The page remembers the idea id returned by the first save and sends it with the next validation, so editing the idea and validating again becomes version 2 of the SAME idea (the what-if flow: read the suggested change on the verdict card, press the edit button, change the idea, validate again). A save problem is shown under the verdict and never hides the verdict.

