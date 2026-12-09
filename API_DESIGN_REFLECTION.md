# Makarios Luxury: API Design Reflection

**GitHub repository:** https://github.com/zarekcodes/makarios-luxury\
**Live site:** https://makarios-luxury-production.up.railway.app

Zarek Larry · SDEV 3310 API Design and Development · Fall 2026 · Submitted December 9, 2026

---

## 1. Client-Server Architecture Reflection (CLO 1)

![Figure 1. Who talks to the server, and what comes back.](docs/reflection/client-server.png)

**Components and communication.** The system is a client-server architecture. The client is the device the user is viewing from: a browser on a buyer's phone or computer. The server is the FastAPI app hosted on Railway, which runs the backend logic and the API endpoints and keeps the data in Postgres. When the client makes a request, the server answers with HTML: the full page for a normal request, or, when the request comes from htmx, only the section of HTML that holds the form instead of the entire page. The owners use the same server through the admin at `/admin`, and `/api/health` is the one endpoint that answers in JSON.

**Swapping a side.** If the browser were swapped for a mobile app, the app couldn't use the HTML my endpoints return today, so the server would need to return the same data as JSON. I'd add that through the request itself: the client says which format it wants in the `Accept` header, and the endpoint answers in JSON or HTML to match, the same way my inquiry route already reads the `HX-Request` header to choose between a full page and a fragment. Because the rules live in `app/services/` and the routes stay thin, a JSON answer could reuse the same checks and saves, so I don't expect this to be difficult to implement.

**Where it's too tightly coupled.** The tightest coupling is how the server answers htmx. htmx doesn't swap in a 4xx response by default, so when an htmx request has errors, my server sends them with a 200 instead of a 422 or 429. Buyers never see status codes, so it doesn't affect them, but htmx does read them, which means the server changed its answers to fit one client library. htmx 2 has a `responseHandling` setting that can swap 422 and 429 responses in, and knowing the change is that simple, I would make it: the server could then send the honest status code to every client, which would also make debugging issues easier.

---

## 2. Service Decomposition (CLO 2)

![Figure 2. The layers. Each one only calls the one to its right.](docs/reflection/layers.png)

**The layers and why.** The backend is split into routes, which take in a request and choose the answer; services in `app/services/`, which hold the rules; and models, which are the database tables. I drew the line there so each rule is written once. A watch's status can be changed two ways, from the admin dashboard or from the app's command line on Railway, and both call the same `set_status()` service, so one edit applies everywhere. If each door kept its own copy of the rule, the two would drift: a change made in one and forgotten in the other would make the result depend on which door the owner used, when they're meant to be two ways to do the same thing.

**A responsibility in the wrong place.** `client_address()`, which works out a buyer's IP address from the proxy headers, lives in `app/admin.py`, but the public inquiry route imports it from there. It doesn't belong in the admin file. It's request handling rather than a business rule, so it fits beside the routes: the route works out the address and hands it to the rate limit, so the service layer already has the address it needs to check against. The admin's login throttle uses it too, so I'd move it into a small module that both `pages.py` and `admin.py` import from. That would also prevent admin changes from affecting the core functionality of the storefront.

**At scale.** The first piece I'd split off is photo processing, because it could easily become an asynchronous service. Turning an owner's upload, which can be a large phone photo, into three small WebP files is heavy work that can take a while, and today the owner waits for it during the upload. No buyer ever waits on it, because the photos are processed once, when the owner uploads them, and buyers only receive the finished files. With a clear input (one uploaded image) and output (three WebP files), it could run on its own: the upload returns right away and the photo appears once it's ready.

---

## 3. State Management: Stateful vs. Stateless (CLO 3)

**What's stateless.** The storefront pages are stateless: the server doesn't need to remember anything about a buyer from an earlier request. Everything a request needs is attached to its URL. `GET /watches/aurelian-meridian-chronograph` carries the watch's slug, and that's all the server needs to look it up and answer, for any visitor, on any server. The watches themselves are stored in Postgres and their photos on the Railway volume, but that's stored data, not memory of the client between requests.

**Where I keep state, and the tradeoff.** Two things are remembered between requests. The owners' admin login is kept in a signed browser cookie. The inquiry rate limit, 5 an hour per IP address, is counted in the server's memory, where a client can't reset it the way it could delete a cookie. The tradeoff is that those counts reset on every deployment, and with two servers each would keep its own count, so one person could send 10 an hour instead of 5. Fixing that would mean tracking the counts in a shared store, such as Redis, that both servers read and write. Makarios runs as a single server, a layered monolith, so there's no need for that additional complexity for the problem it's solving.

---

## 4. REST API & Resource Design (CLO 4)

**Core resources** (complete list, from `app/routes/` and `app/main.py`)

| Resource | URL | Methods | Representation |
| --- | --- | --- | --- |
| Featured watches (home) | `/` | GET | HTML page |
| Watch collection | `/watches` | GET | HTML page (every unsold watch, newest first) |
| One watch | `/watches/{slug}` | GET | HTML page; 404 for an unknown slug; a sold watch keeps its page |
| Inquiry about a watch | `/watches/{slug}/inquiry` | POST | Creates an inquiry; nested under its watch |
| Health | `/api/health` | GET | JSON |
| Owner CRUD (watches, photos, inquiries) | `/admin/...` | GET, POST | SQLAdmin's own URL scheme |
| Static files, photos | `/static/...`, `/media/...` | GET | Files |

**Why this URL structure.** Watches are addressed by a slug, such as `/watches/aurelian-meridian-chronograph`, rather than a database number, because from a human readability standpoint it's much easier to follow and know the brand and model being referenced from the URL itself. The inquiry is nested under the watch it's about, `/watches/{slug}/inquiry`, so the request's own address says which watch it concerns, with no separate watch field in the form to leave out or tamper with. Each inquiry is then saved linked to its watch, which lets the owners see how many inquiries are tied to a specific model rather than only a total for all inventory combined.

**One I'd redesign.** I'd rename `/watches/{slug}/inquiry` to the plural `/watches/{slug}/inquiries`. Each POST creates one of many inquiries, and REST names the collection, not the single item. Having one name with different methods makes sense: the buyer's form would POST to it to create an inquiry, and the owners' admin could GET the same address for analytics, to gauge interest in a specific model. With the singular name, that analytics view would need a second, different address for the same resource.

**Supporting what each client needs.** Buyers view watches and inquire about them: `/watches` lists every watch in stock, `/watches/{slug}` shows one, and the POST to its inquiry route asks about it. The owners do the adding and managing through the `/admin` dashboard: adding and editing watches, setting their status, uploading and ordering photos, and working through the inquiries. Every client action has a route. Deleting a watch isn't built yet (#69).

**A departure that was the right call.** REST's standard answer to a POST that creates something is `201 Created`. After a buyer sends an inquiry without JavaScript, my server answers `303 See Other` instead, back to the watch's page. That tells the browser to redirect and use a GET request, so refreshing the confirmation reloads the page instead of posting the inquiry again and saving a duplicate. A 201 is meant for API clients that read its `Location` header; a browser would stay on the POST.

---

## 5. HTTP Methods, CRUD & Response Design (CLO 5)

**CRUD and HTTP methods.** Buyers read with GET and create an inquiry with POST. The owners create and update watches, photos and inquiries through the admin, and every one of those changes is also a POST, never PUT, PATCH or DELETE. That's the departure from the typical mapping, and the reason is that a plain HTML form can only send GET and POST. Every page has to work without JavaScript, so the forms are the interface, and POST is how they change things.

**Categories of success and failure.** Separate answers give a full picture of what's going on, because each tells the client something different. A 404 means there's no such watch, for example a mistyped URL. A 409 means the watch conflicts with the request: it's sold, so the buyer is too late. A 422 means a field failed its check and the form's POST was rejected, with what they typed kept. A 429 means too many inquiries were sent in an hour. A 303 is success, redirecting the browser to the updated page. The one deliberate exception is a bot: a hidden field that people never see but bots fill in acts as a honeypot, and when it's filled the server answers with the same 303 as a success and saves nothing, so the bot continues as normal with no idea it has already been figured out.

**Getting it wrong, then fixed.** The inquiry offer field used to accept `²`. My form validation saw it as a perfectly valid number, because `str.isdigit()` is true for superscript digits, but `int()` can't convert it, so the server crashed with a 500. The buyer would lose everything they'd typed, and would have no information about what went wrong, so it would just look like my server was broken. After the fix in PR #96 (`isdecimal()`), the same input gets a 422: the form comes back with everything they typed kept and a message beside the offer field, so the buyer can correct it and send the inquiry.

---

## 6. API Specification & Documentation (CLO 6)

**How it's documented.** The main documentation is the OpenAPI spec that FastAPI generates from the route code, viewable at `/docs` and `/redoc` in development; production hides it, because a live storefront has no one to read it. Docs generated by the code are dynamic: when a route changes, the list of routes and their fields updates immediately, with no separate document to forget. Alongside it, the Postman collection and the README are maintained by hand.

**Spec excerpt:** `POST /watches/{slug}/inquiry`, from `/openapi.json`

```json
{
  "summary": "Send Inquiry",
  "requestBody": {
    "application/x-www-form-urlencoded": { "schema": { "$ref": "#/components/schemas/Body_send_inquiry_watches__slug__inquiry_post" } }
  },
  "responses": {
    "200": "htmx only: the confirmation, or the form with its errors.",
    "303": "Sent, without htmx: back to the watch's page, confirmed.",
    "404": "No watch has this slug.",
    "409": "The watch is sold: no form, sourcing instead.",
    "422": "Something typed is wrong: the form again, kept.",
    "429": "Over 5 inquiries this hour from this address."
  }
}
```

**Why I'm proud of this part.** These docs are the commandments of the API's design and operability. The inquiry route's entry lists every answer it can give and what each one means, so making additions, onboarding a new developer, or coming back to the project after a few weeks or months away is simple, with a source of truth to refer to. The descriptions are still text written by hand in the code, so `tests/test_openapi.py` makes sure the docs stay true: it sends the requests that produce each code and fails if the route and the spec disagree.

**A gap between the docs and the behavior.** The autogenerated spec says the watch page, `GET /watches/{slug}`, can return a 422 Validation Error, but it never can: any text is a valid slug, and an unknown one is a 404. FastAPI adds that 422 by default to every route that takes parameters, so the generated docs make a promise the route never keeps, and a developer reading them would plan for an error that never comes. I'd close it by extending `tests/test_openapi.py` to check the watch page's documented answers against its real ones. That test would fail today, and in the event something changed later it would fail in CI before the change could merge, so the spec has to be corrected to match.

---

## 7. Synchronous vs. Asynchronous API Design (CLO 7)

**One sync, one should-be-async.** Every page route, such as `GET /watches/{slug}`, is a plain `def`, because SQLAlchemy is synchronous in this project: when a route queries Postgres, its thread sits and waits for the answer. FastAPI runs a plain `def` on its thread pool, one thread per request, so that wait doesn't affect any users aside from the one who made the request. What should be async is anything that waits on an outside service. Notifications to the owners when a new inquiry arrives (email, a Discord webhook or an SMS text, #32, not built yet) should be async, and so should the AI and machine-learning features I have planned for automating my inventory search and pricing, which would run through the OpenAI or Claude API, or on a machine on my home network running a model I've trained myself. The justification is the same for both: don't tie up resources or a thread waiting on a long-running process on separate hardware from Railway.

**If it were reversed.** Labeling a database route `async def` while SQLAlchemy stays synchronous would put the blocking query on the event loop itself. That would cause a hang-up for all users until the query returned, not only for the user who made the request.

**The feature that forces async, and the option I'd pick.** The owner notifications force async, and I'd send them through a durable queue rather than FastAPI's `BackgroundTasks`. The inquiry is already saved before anything else happens, so I'd add a queue table to the database that links to each inquiry, with a flag for whether its notification was sent or failed, so a send that fails or is interrupted by a restart is still there to retry. A Discord webhook would be the first channel: my co-owner and I are both gamers, so we're more likely to see or hear a Discord notification on our PCs or phones before we see an email. This is a different choice from the rate limit in §3 because the cost of losing each is different. If a restart wipes the rate-limit counts, a spammer gets about 5 more inquiries, which won't strain an app that only has 3 to 10 listings at a time. A lost notification could mean a buyer who never hears back, and that ties directly to revenue. Making the notifications the high-certainty job is what makes the most business sense.

---

## 8. API Testing & Conformance (CLO 8)

**Testing strategy.** The project has 344 tests, run by GitHub Actions on every push and pull request, on SQLite and on Postgres. Unit tests catch broken components of the system in isolation: the inquiry form's rules, for example, or the rate limit tested with a fake clock so a test can move an hour ahead instead of waiting. Integration tests catch the whole system's functionality end to end, sending a real request through the route, the service and a test database with all the components pieced together like production will be, then checking the status code and the page, such as a 409 for an inquiry about a sold watch. I use both because a unit test points to the exact piece that broke, while an integration test catches the pieces not fitting together.

**Verifying conformance to the contract.** Three things check that the API does what its documentation promises: `tests/test_openapi.py` compares the inquiry route's documented status codes with the codes real requests produce, there's one integration test for each answer the route gives (303, 422, 429, 409 and 404), and the Postman collection replays one request per answer against a local server, checking each status code. Rather than someone clicking around and deciding it works, they verify the written spec remains true, with the added layer that CI will fail if it doesn't remain true, so a change that breaks the contract can't merge.

**A bug the tests now catch.** On November 18, Pillow, the image library, was listed as a development-only dependency. CI installed the development packages too, so every test passed, but production installs only the runtime dependencies, and the deploy crashed. I rolled back, moved Pillow to the runtime list, and added `tests/test_dependencies.py`, which fails if anything the app imports isn't a runtime dependency. That one is burned into my memory: production has to install the same dependencies the app uses in development, with only the tools for testing kept in the development group.

---

## 9. Real-World Grounding & Lessons Learned

**A decision tied to a production concern.** The inquiry rate limit counts per IP address, which is a security concern as much as a spam one. On Railway every request arrives through Railway's proxies, so the buyer's real address is in the `X-Forwarded-For` header, and anyone can write that header themselves. If the app trusted it, an attacker could send a made-up address with every request and never be limited. Setting the number of proxy hops (`MAKARIOS_PROXY_HOPS`, 2 on Railway) tightens the accuracy of the rate limiting: the app only reads the entry Railway's own proxy generated rather than what an attacker could spoof. That bypass was found in the login throttle on November 1 and fixed before launch.

**What I'd do differently.** Rebuilding the API layer today, I'd name the inquiry resource as a plural collection from the start: `/watches/{slug}/inquiries` instead of `/inquiry`. The buyer's form would POST to it to create an inquiry, and the owners' admin could GET the same address for analytics, to gauge interest in a specific model. With the singular name, that view would need a second address for the same resource, so getting the name right on day one would keep the API consistent as it grows.

**Where I used AI.** The system design, architecture and functionality decisions were mine. I had Claude Code doing the majority of the code implementation and documentation throughout the project. For this final report, I also had Claude interview me and stress-test every response against the real code and documentation, to make sure everything was properly aligned with what actually happened; the answers and the reasoning are my own. I can defend every decision above without AI help. Working through this document, and asking questions about any component I didn't fully understand, has left me confident in the internals of how the system came together.
