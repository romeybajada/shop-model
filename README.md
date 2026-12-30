# Shop model

Predicts whether an item in the shop will sell, from its price.

## Requirements

- Python 3.14 with the venv module, the same version as the Dockerfile and the CI workflow
- git and make
- Docker with the Compose plugin, for `make build`, `make up` and `make ci`

On Ubuntu:

```bash
sudo apt install python3.14 python3.14-venv git make
```

## Install

Run these from this folder, the one with pyproject.toml:

```bash
python3.14 -m venv .venv
source .venv/bin/activate
make install
cp env.example .env
```

`make install` installs the pinned packages in requirements.txt, then this package with
its dev tools (pytest, ruff, pandera, hypothesis). Edit .env for your machine and set
your own `DB_PASSWORD`. .env is never committed; env.example holds placeholders only.

## Data

| File | Rows | What it holds |
|---|---|---|
| data/prices_v2.csv | 560 | Dated listings from November 2025 to August 2026: description, price and whether it sold |
| data/holdout.csv | 120 | The eight weeks from 31 August 2026. Cut once, never edited, never trained on |

The holdout is frozen by its SHA-256 fingerprint, `holdout_sha256` in config/config.yaml.
Never edit it: if it changes, the gate refuses to run. .gitattributes stops git from
changing its line endings.

The model trains on the rows before `holdout_start`. `train_start` in config.yaml sets
where training begins: it is `2026-08-03`, the launch of the premium range, so the model
learns from the weeks after buyers' behaviour changed. Set it to `null` to train on
every row before the holdout.

## The pipeline

Every check runs from the Makefile, with the virtual environment active. `build` and
`up` also need Docker running. To run the whole pipeline in order:

```bash
make ci
```

`make ci` runs lint, test, validate, gate and build, and stops at the first one that fails.

| Target | What it does | Fails when |
|---|---|---|
| `make install` | Installs the pinned requirements and this package with its dev tools | A package cannot be installed |
| `make lint` | ruff checks src and tests for errors and bad style | A ruff rule is broken |
| `make test` | pytest runs every test, including the range and quality-check tests | Any test fails |
| `make validate` | Checks both data files against the pandera schema, and that the holdout is later than, and separate from, the training data | A row, column or the split is invalid |
| `make gate` | Trains on the rows before the holdout, then scores the frozen holdout | The gate metric is below the threshold in config.yaml |
| `make build` | Builds `shop-model:<version>` and `shop-model:<version>-<commit>`, the version read from pyproject.toml | The image does not build |
| `make up` | Starts the API, database and monitoring with Docker Compose, using that version | Compose fails |
| `make publish` | Pushes both image tags to the registry; run by CI on `main` only | The push is refused |
| `make version` | Prints the version | Never |
| `make ci` | Runs lint, test, validate, gate and build, in that order | Any of them fails |

### The quality gate

`make gate` prints every metric on the holdout, the accuracy of always predicting the
majority class, and a 95 % bootstrap interval for the gate metric. The gate metric and
threshold are `gate_metric` and `gate_threshold` in config.yaml: accuracy, at least 0.70.
The current model scores 0.767 (interval 0.683 to 0.842).

`shop-gate` exits with:

| Code | Meaning | Who acts |
|---|---|---|
| 0 | Pass | Nobody |
| 1 | The model is below the threshold on the holdout | The model's owner: retrain, or argue for a new threshold in writing |
| 2 | data/holdout.csv no longer matches its fingerprint | Whoever changed it: `git checkout data/holdout.csv` |
| 3 | A data file is missing | Check `DATA_PATH` in .env and the paths in config.yaml |

`make` reports these as `Error 1`, `Error 2` or `Error 3` on its last line.

To score the random 20 % split instead of the holdout, for comparison:

```bash
make gate GATE_SPLIT=random
```

### The version

The version lives only in pyproject.toml. `make build`, `make up` and `make publish` read
it from there and pass it into the image as `APP_VERSION`, the version of the code,
which `/ready` reports. The model has its own version, from the registry (see Tracking
and the model registry). To release a new version, see Continuous integration below.

## Continuous integration

GitHub Actions runs the pipeline on every push and every pull request, using
.github/workflows/ci.yml. Each run starts on a fresh Ubuntu machine, installs the
project with `make install`, copies env.example to .env (placeholders only, never real
secrets), and runs `make ci`: lint, test, validate, gate and build. A failing step turns
the `ci` check red. The `main` branch requires that check to pass before a pull
request can be merged.

On a push to `main`, and only if `make ci` passed, the workflow logs in to the GitHub
container registry with the run's own `GITHUB_TOKEN` and runs `make publish`. That
pushes the image `make ci` just built and checked, not a second build, to:

```
ghcr.io/romeybajada/shop-model:<version>
ghcr.io/romeybajada/shop-model:<version>-<commit>
```

The first tag is the version from pyproject.toml. The second adds the short commit hash,
so it always identifies the exact code the image was built from. Pull requests and
other branches run the checks but never publish. Published images are listed under
Packages on the GitHub profile.

To pull an image (if the package is private, first run `docker login ghcr.io` with a
personal access token (classic) that has the `read:packages` scope):

```bash
docker pull ghcr.io/romeybajada/shop-model:0.6.0
```

### Releasing a new version

1. Change `version` in pyproject.toml, for example to `0.6.1`.
2. Commit and push to `main`, or merge a pull request into it.
3. When the run passes, `ghcr.io/romeybajada/shop-model:0.6.1` is published. The image
   tag, the Docker build argument and the `APP_VERSION` the API reports all come from
   that one line. A new model needs no new release: register it and move the alias.

If the gate or any other check fails, nothing is published.

## Test

```bash
make test
```

The tests cover the features and training (tests/test_shop_model.py), the validator,
split check and gate (tests/test_quality_checks.py), and two rules that must hold for
every price from €1 to €120 (tests/test_ranges.py): the probability stays between 0 and
1, and a higher price never makes a sale more likely.

## Train

```bash
shop-train
```

The model is trained on the training window (see Data), scored on the frozen holdout,
saved to models/model.joblib, and recorded as a run in MLflow (see below). Shared
settings are in config/config.yaml; settings for your machine go in .env, which
overrides config.yaml.

To train without recording a run, for example with no MLflow server:

```bash
MLFLOW_TRACKING_URI=none shop-train
```

## Tracking and the model registry

Every training run is recorded in MLflow: its parameters, its metrics on the holdout,
the git commit, and the SHA-256 of the data and the holdout. Models that pass the gate
can be registered as numbered versions of `shop_model`, and aliases name the version
production should serve.

### Start MLflow

MLflow runs as a service in compose.yaml, keeping its records in a database called
`mlflow` in the same Postgres as the predictions, and the saved models in the
`mlflow-artifacts` volume.

```bash
docker compose up -d db
docker compose exec db createdb -U shop mlflow    # once, on a database volume older than Session 6
docker compose up -d --build
```

Open http://localhost:5000. On a VirtualBox VM, forward host port 5000 to guest port 5000.

On macOS, the AirPlay Receiver also listens on port 5000, so the mlflow container
stays `Created` and the browser shows a 403 page. Turn it off in System Settings,
General, AirDrop & Handoff, AirPlay Receiver.

`MLFLOW_TRACKING_URI` in .env tells `shop-train` and `shop-registry` where MLflow is:
`http://localhost:5000` from your machine.

### Train and compare

`--train-start` overrides `train_start` in config.yaml for one run:

```bash
shop-train --train-start none
shop-train --train-start 2026-06-01
shop-train --train-start 2026-08-03
```

Open the `shop_model` experiment in MLflow, tick the runs and choose **Compare**.
A run that fails the gate is still recorded, with `gate_passed` set to `false`.
Do not choose a training window by its holdout score: the holdout only says pass or fail.

### Register a model

```bash
make register
```

This trains and records a run, then registers it as the next version of `shop_model`,
but only if:

- the run passed the gate (its `gate_passed` tag is `true`), and
- the code was committed (its `git_dirty` tag is `false`), so the run can be rebuilt
  from its commit.

Otherwise `shop-registry` refuses and exits with 1. Commit first, then run
`make register` again. To register an earlier run, pass its ID:
`shop-registry register --run-id <run id>`.

### Name versions with aliases

Versions never change; aliases move. `champion` is the version production serves;
`challenger` is a candidate compared against it.

```bash
shop-registry alias champion 2
shop-registry alias challenger 1
shop-registry show
```

Expected:

```
version   1  accuracy 0.758  train_start 2026-06-01  challenger
version   2  accuracy 0.767  train_start 2026-08-03  champion
```

Versions and aliases are also under **Models** in MLflow.

| Command | What it does |
|---|---|
| `shop-train [--train-start DATE\|none]` | Trains and records a run |
| `make register` | Trains, then registers that run if it passed the gate and the code was committed |
| `shop-registry register [--run-id ID]` | Registers the last run trained here, or the one named |
| `shop-registry alias NAME VERSION` | Points an alias at a version |
| `shop-registry show` | Lists versions, their gate metric, training window and aliases |

## Run the API

With the virtual environment active and MLflow running, the API serves
`shop_model@champion` from the registry:

```bash
uvicorn shop_model.api:app --host 0.0.0.0 --port 8888
```

To work offline, without MLflow, serve the local copy `shop-train` saves instead:

```bash
MODEL_URI=models/model.joblib uvicorn shop_model.api:app --host 0.0.0.0 --port 8888
```

In a second terminal, check that it answers:

```bash
curl localhost:8888/health
curl -X POST localhost:8888/predict -H "Content-Type: application/json" -d '{"price": 20}'
```

Expected: `{"status":"ok"}` and `{"price":20.0,"probability_sold":0.975,"model_version":"shop_model/2"}`
(`file:models/model.joblib` when serving the local file).
Interactive documentation is at http://localhost:8888/docs. Stop the server with Ctrl+C.

## Run in Docker

Needs Docker; no virtual environment required. The image holds the code only: the API
loads its model when it starts, from the registry or from a file you mount. On its own,
with no registry to reach, it stays alive but never ready (see Ready and rolling back).
Mount the models folder and point `MODEL_URI` at the file `shop-train` saved:

```bash
make build
docker run -d --name shop-api -p 8888:8888 -v "$(pwd)/models:/app/models" -e MODEL_URI=models/model.joblib shop-model:0.6.0
```

`make build` tags the image with the version from pyproject.toml. Check that it is
running and answers:

```bash
docker ps
curl localhost:8888/health
curl -X POST localhost:8888/predict -H "Content-Type: application/json" -d '{"price": 20}'
docker logs shop-api
```

Stop and remove the container:

```bash
docker stop shop-api
docker rm shop-api
```

To run the published image instead of building one, replace `shop-model:0.6.0` with
`ghcr.io/romeybajada/shop-model:0.6.0`.

### Configuration

Settings are passed as environment variables, never baked into the image:

```bash
docker run -d --name shop-api -p 8888:8888 -e LOG_LEVEL=WARNING shop-model:0.6.0
docker run -d --name shop-api -p 8888:8888 --env-file .env shop-model:0.6.0
```

`MODEL_URI` chooses the model: `models:/shop_model@champion` (the default) or a file path.

## Run with Docker Compose

Starts the API together with a PostgreSQL database that stores every prediction, and
MLflow, from which the API loads `shop_model@champion`.
Needs Docker with the Compose plugin (`docker compose version`). Compose reads the
database password from `DB_PASSWORD` in .env, so create it first (`cp env.example .env`)
and set your own password.

From this folder, the one with compose.yaml:

```bash
make up
docker compose ps
```

`make up` builds the image and starts the services with `APP_VERSION` set from
pyproject.toml. Plain `docker compose up -d --build` also works, but the version is
then `dev`. `db` should show as `(healthy)`, and `api` and `mlflow` as `Up`. Check which
model the API loaded:

```bash
docker compose logs api | grep Serving
```

Expected: `Serving shop_model/2 (from models:/shop_model@champion), app version 0.6.0`.
Send a few requests:

```bash
curl -X POST localhost:8888/predict -H "Content-Type: application/json" -d '{"price": 8}'
curl -X POST localhost:8888/predict -H "Content-Type: application/json" -d '{"price": 20}'
curl -X POST localhost:8888/predict -H "Content-Type: application/json" -d '{"price": 35}'
```

Expected probabilities: 0.997, 0.975 and 0.747. Check that they were stored:

```bash
docker compose exec db psql -U shop -d shop -c "SELECT * FROM predictions;"
```

Each row holds the time, the price, the probability and the registered model version
that made it (`shop_model/2`). Rows from before Session 6 hold the code version instead.

Useful commands:

| Command | What it does |
|---|---|
| `docker compose logs -f api` | Follow the API's log (Ctrl+C to stop) |
| `docker compose exec db psql -U shop -d shop` | Interactive psql session (`\q` to leave) |
| `docker compose stop api` / `start api` | Stop or start one service |
| `docker compose down` | Remove the containers; the stored predictions are kept |
| `docker compose down -v` | Also delete the database volume and its data |

The predictions table is created by db/init.sql, which only runs on an empty database.
After changing init.sql, run `docker compose down -v` and start again.

## Ready and rolling back

### Alive and ready

The API answers two different questions:

| Endpoint | Question | Answers |
|---|---|---|
| `/health` | Is the process alive? | Always `200 {"status":"ok"}` while it runs |
| `/ready` | Can it do useful work? | `200` once a model is loaded; `503` until then |

```bash
curl localhost:8888/health
curl localhost:8888/ready
```

Expected:

```
{"status":"ok"}
{"ready":true,"model_version":"shop_model/2","app_version":"0.6.0"}
```

`model_version` is the registered model being served; `app_version` is the code, from
pyproject.toml. The two change independently.

The API loads the model once, when it starts, in the background. If MLflow cannot be
reached, `/health` still answers 200, but `/ready` and `/predict` answer 503 and the
log repeats `No model loaded yet, retrying in 5 s`. When MLflow comes back, the API loads
the champion and becomes ready by itself, without a restart. A platform such as
Kubernetes restarts a service that is not alive, and sends no traffic to one that is
alive but not ready.

### Rolling back the model

The API serves whichever version the `champion` alias points to, and reads it only at
start-up. To roll back, move the alias and restart the API:

```bash
make champion V=1
curl localhost:8888/ready
```

Expected: `{"ready":true,"model_version":"shop_model/1","app_version":"0.6.0"}`. A
prediction for €40 now answers 0.418 instead of 0.554, and new rows in the predictions
table say `shop_model/1`. No image is built or pulled, and the code stays at 0.6.0. To
undo it, `make champion V=2`. Use `shop-registry show` to see which version holds which
alias.

| Problem | What you see | What to do |
|---|---|---|
| MLflow is down when the API starts | `/health` 200; `/ready` 503 | Start MLflow (`docker compose up -d mlflow`); the API becomes ready by itself |
| No version holds the champion alias | The log keeps saying `No model loaded yet` | `shop-registry show`, then `make champion V=<version>` |
| The alias moved, but nothing restarted | The API still serves the old version | Restart the API; `make champion` does both |
| A new version gives odd probabilities | Probabilities far from the previous version's | Check the run's `vat_rate` parameter matches config.yaml: training and serving must use the same rate |

## Monitoring

`make up` also starts Prometheus and Grafana (from monitoring/compose.yaml). The API
reports its metrics at `/metrics`:

```bash
curl localhost:8888/metrics
```

Open the **Model service** dashboard at http://localhost:3000 (no login needed).
Prometheus is at http://localhost:9090; Status, then Target health, shows whether
it can reach the API. On a VirtualBox VM, forward host port 3000 (and 9090 if wanted)
to the same guest port.

The panels are empty until requests arrive. Generate traffic, with the virtual
environment active:

```bash
python3 monitoring/traffic.py --field price --mean 23 --sd 12 --duration 300
```

This sends about 5 requests per second for 5 minutes, with prices around €23. On the
dashboard, requests per second rises to about 5, latency stays low, and the average
input value settles around 23 to 24.

To simulate drift (a premium range raising prices), run it with a higher mean:

```bash
python3 monitoring/traffic.py --field price --mean 35 --sd 12 --duration 300
```

The input panels shift while request rate and latency stay the same.

## The knowledge layer

What the listings never say about a product (its categories, material and range, what it
goes with, the words staff use for it) lives in `kg/`, written against the schema in
`kg/schema.yaml`. The decision to add this layer is recorded in
`docs/adr/0001-knowledge-layer.md`.

```bash
make profile                 # listings against the catalogue
make ask                     # the staff questions, keyword-based vs knowledge-based, scored
make ask ROUTE=keyword SHOW=--show
make sales BY=range          # sell-through by department, material or range
make kg-version              # the version of the knowledge
```

### Changing and releasing the knowledge

A change to `kg/` is reviewed like a change to the code: make it on a branch and open a
pull request into `main`. The `ci` check runs `make test`, which checks that every file
conforms to the schema, that neither hierarchy has a cycle, and that every competency
question in `kg/questions.yaml` still gives its expected answer. The branch rule blocks
the merge until it passes.

The knowledge has its own version, the `version` line of `kg/schema.yaml`, separate from
the code's version in `pyproject.toml`. To release a change, raise it (1.1 for knowledge
added or corrected, 2.0 for a schema change that files or queries depend on), merge, then:

```bash
make kg-release              # runs the tests, refuses uncommitted changes, tags kg-v<version>
git push origin kg-v1.1
```

A tag is never reused.

## The knowledge graph

From Stage 17 the release in `kg/` and the listings are built into an RDF graph, the store
`kg/build/shop.nt`, and the staff questions are answered from it in SPARQL. The store is
derived, so it is not committed (`kg/build/` is in `.gitignore`); it is rebuilt from `kg/`
and `data/`.

```bash
make kg-clean                # empty the store
make kg-load                 # build it; a second load changes nothing
make kg-count                # triples, instances per class, the release and the sha256
make kg-ask                  # the questions in SPARQL, scored
make kg-check                # what make ci runs: build from nothing, load twice, answer every question
```

Every resource is named by an IRI minted from its key, so the same files always give the
same store and the same sha256. `make kg-release` runs `kg-check` and records the first 16
characters of that sha256 in the tag (`git tag -n`).

### Going back to a release

Restore the files of an earlier release and rebuild from nothing. From Stage 19 use
`git restore --source`, not `git checkout`: it also removes files the earlier release did not
have, such as `kg/sources.csv`. See [Accepting a batch](#accepting-a-batch) for the full
procedure, on a temporary branch.

If the sha256 `make kg-check` prints matches the one in the tag's message, the store is
exactly the one that was released. To withdraw a later release, commit the restored files
through a pull request (or `git revert` the commits that changed `kg/`).

## The ontology and the shapes

From Stage 18 the schema of `kg/schema.yaml` is also written in two standard files, kept
separate because they do different jobs:

- `kg/ontology.ttl` (RDFS and OWL) says what the words mean: the classes, which class is a
  kind of another, and what each property connects. A reasoner uses it to add statements
  (for example, `goesWith` holds both ways). It never rejects data: in an open world a
  missing name is unknown, not wrong.
- `kg/shapes.ttl` (SHACL) says what the data must look like: one key in the shop's form, a
  name that is not empty, exactly one range, a price above zero. A validator checks every
  resource against it and names each one that fails. `make ci` runs it on `kg/`.

### Checking a batch

A supplier's file goes in `incoming/`. Check it before anything in `kg/` changes; none of
these commands writes to `kg/` or the store:

```bash
make kg-validate BATCH=incoming/harbour-cookware.csv   # which product fails which condition
make kg-try BATCH=incoming/harbour-cookware.csv        # which staff answers the batch would change
make kg-infer BATCH=incoming/harbour-cookware.csv      # what a reasoner adds
```

A batch that conforms is not necessarily right: the shapes check form, so a product the shop
already sells under another key, or a real but wrong category, passes. Those are decided by
a person.

## Accepting a batch

From Stage 19 a supplier's batch becomes part of the knowledge only through reviewed files.
Three decide what is accepted, and each line in them has an author and a reviewer:

- `kg/supplier_map.csv`: for every key a supplier uses, which product of the shop it is.
  `add` adds it (under the same key or a new one, e.g. `HC_0518` becomes
  `stainless-saucepan-18`); `same` records it as a source of a product the shop already
  sells, so nothing is added.
- `incoming/<batch>.corrections.csv`: the fields a person corrected, each with a reason and
  who reviewed it (the jam pan's missing name, the tray moved to serveware).
- `kg/shapes.ttl`: what the result must look like. Nothing is written unless it conforms.

A batch must also be listed in `kg/suppliers.yaml`, with its supplier and the date it was
received.

```bash
make kg-plan BATCH=incoming/harbour-cookware.csv     # row by row: add or same, and what was corrected
make kg-accept BATCH=incoming/harbour-cookware.csv   # write to kg/ if the result conforms; safe to run again
make kg-load && make kg-source                       # where each product came from, and under which key
make kg-propose BATCH=incoming/harbour-cookware.csv  # a language model's proposals, for a person to review
```

The model only proposes: its output goes to an ignored working file, and `make ci` never
calls it. What is accepted is what a person wrote in the corrections file.

### Releasing and publishing

Raise the version in `kg/schema.yaml` and merge through a pull request. The run on `main`
creates the tag `kg-vX.Y` with the fingerprint of the store it checked, and attaches the
store to a GitHub release; nobody tags by hand. `make kg-publish` loads the checked store into
GraphDB, in a named graph for that release (`docker compose up -d graphdb` first, with
`GRAPHDB_LICENSE` set in `.env`). GraphDB holds a copy for answering queries: a change made
there is lost at the next publish. The knowledge is changed in `kg/` only.

### Going back to a release

On a clean working tree, restore an earlier release on a temporary branch, check its
fingerprint against the tag, and return:

```bash
git switch -c verify-kg-rollback
git restore --source kg-v1.0 -- kg/
make kg-check                  # release 1.0, sha256 ea33e49e25b7c6a5, as in: git tag -n1 kg-v1.0
git restore --source HEAD -- kg/
make kg-check                  # back to the current release
git switch main
```

## Session 9, Stage 20: document retrieval

Use the Session 09 document as the main walkthrough. Work at the repository root, on a branch from the completed Stage 19 (`kg-v1.1`). The archives are reference end states, not replacements for your Git history. Do not overwrite `.env` or commit generated artefacts. Stage 20 adds `retrieval/`, `src/shop_model/retrieval.py`, `src/shop_model/embedding.py`, `tests/test_retrieval.py` and changes `Makefile`, `pyproject.toml`, `.gitignore` and this README. There are no additional dependencies in the stage.

```bash
make install
make kg-check
make retrieval-index
make retrieve R=vector K=3 Q='How do I clean the walnut serving board?'
make retrieve R=dense K=3 Q='How do I clean the walnut serving board?'
make -s retrieval-eval K=3 > /tmp/s09-main.json
make -s retrieval-eval K=3 SUITE=challenge > /tmp/s09-challenge.json
pytest -q tests/test_retrieval.py
make ci
```

The reference graph remains release 1.1, with 4,405 triples and fingerprint prefix `68a6dcc532def77d`. The index snapshot contains 24 fictional passages from `retrieval/documents.yaml` (corpus 1.0), graph and corpus fingerprints and the index specification. Both text routes fit their vectors in memory. `R=dense` is eight-dimensional LSA, not a neural embedding model. Evaluation uses the same fixed labels for all routes; do not modify either fixture to improve a result. The Stage 20 default is `vector`; after Stage 21 the same evaluation commands report six routes. No retrieval score threshold is imposed by CI. The generated index is ignored by git.

Optional: with the local Ollama endpoint configured and running, `ollama pull nomic-embed-text`, then `make retrieval-eval NEURAL=1`. `NEURAL=0` or omission does not call Ollama. This route is not required by CI. Record the model digest and the results separately from LSA.

## Session 9, Stage 21: graph-driven evidence

Start from completed Stage 20. Add `retrieval/aliases.yaml`, `src/shop_model/graph_retrieval.py`, `src/shop_model/retrieval_api.py`, `tests/test_graph_retrieval.py` and `docs/adr/0002-retrieval-evidence.md`; update `Makefile`, `pyproject.toml` and the README. Keep the corpus, question sets and graph unchanged. The index target now validates reviewed aliases as well as document metadata. The alias dictionary is constructed at runtime and its fingerprint is returned separately.

```bash
make install
make retrieval-index
make retrieve R=direct Q='How do I clean the walnut serving board?'
make retrieve R=graph Q='How do I clean the walnut serving board?'
make retrieve R=hybrid Q='How do I request a return?'
make -s retrieval-eval K=3 > /tmp/s09-stage21-main.json
make -s retrieval-eval K=3 SUITE=challenge > /tmp/s09-stage21-challenge.json
make retrieval-verify S=product/walnut-serving-board P=madeOf O=material/wood
pytest -q tests/test_retrieval.py tests/test_graph_retrieval.py
```

The graph route returns `care-board` and `care-wood` with zero and two RDF edges respectively. The hybrid defaults to graph results if there are any, otherwise TF-IDF fallback. Compound recognised intents, ambiguous linking and multiple product anchors are not handled by the graph templates. The structured verifier uses the current checked snapshot and five supported predicates, not arbitrary prose.

For the stale-index exercise, use a temporary branch from a clean working tree. Change one sentence of the returns policy without rebuilding, run `make retrieve Q='How do I request a return?'`, observe the refusal, rebuild and repeat. Restore the original document before returning to the stage branch. A change to a source file under `kg/` becomes visible to retrieval only after rebuilding the graph. Do not reuse a knowledge release tag.

Start the local evidence service only after building the index:

```bash
make retrieval-serve
# another terminal on the VM
curl -s http://127.0.0.1:8890/ready
curl -s http://127.0.0.1:8890/retrieve -H 'Content-Type: application/json' \
  -d '{"query":"How do I clean the walnut serving board?","route":"hybrid","k":3}'
curl -s http://127.0.0.1:8890/verify -H 'Content-Type: application/json' \
  -d '{"subject":"product/walnut-serving-board","predicate":"madeOf","object":"material/wood"}'
```

Stop with Ctrl-C. The API listens on loopback, not in the model container. It returns 503 for missing/stale/invalid inputs and 422 for unsupported routes or predicates when the index is ready. It is not a production chatbot. Complete Section 9.2, both evaluations, the verifier and the service exercise, then `make ci` and merge via a reviewed pull request. Read ADR 0002 and retain results for the live session.

### Results and limitations (Session 9)

Run on macOS with the pinned requirements: graph 1.1 `68a6dcc532def77d`, corpus 1.0 `ca422f32`, aliases `4db1702c`, index snapshot `c9abd497` (two builds, same checksum). k = 3. The numbers match the reference tables.

| Route | Main R@3 | Main MRR | Challenge R@3 | Challenge MRR | Empty on unanswerable (main / challenge) |
|---|---|---|---|---|---|
| vector (TF-IDF) | 0.567 | 0.467 | 0.583 | 0.500 | 1/1 / 0/2 |
| dense (LSA, 8 dims) | 0.567 | 0.467 | 0.292 | 0.278 | 1/1 / 0/2 |
| typed | 0.633 | 0.556 | 0.792 | 0.639 | 1/1 / 0/2 |
| direct | 0.133 | 0.200 | 0.000 | 0.000 | 1/1 / 2/2 |
| graph | 0.867 | 0.867 | 0.333 | 0.333 | 1/1 / 2/2 |
| hybrid | 1.000 | 1.000 | 0.917 | 0.833 | 1/1 / 0/2 |

**What the graph contributes.** direct → graph keeps the linking and intent logic and adds only relationship expansion: main R@3 goes from 0.133 to 0.867. Expansion fixed q02 (oak bookends → oak → wood → `care-wood`) and q04 (HC_0518 → stainless saucepan → stainless steel → `care-steel`), where all three text routes scored 0. The relevant passages share no words with the questions: the timber note never says "oak", and no passage mentions the supplier key, which only the Stage 19 supplier map connects to the saucepan.

**A retrieval failure.** c01 "Can the walnut serving board go in the dishwasher?": the graph route returns nothing, while TF-IDF finds `care-wood`. "Dishwasher" is not one of the recognised care words, so the router classed the question as text and the graph route had no pattern to follow, although the product was linked correctly. TF-IDF found `care-wood` only because that passage happens to contain the rare word "dishwasher"; asked "How do I clean the walnut serving board?" (q01), it misses the same passage. The fix is better query understanding, not a bigger graph.

**An unknown claim.** `product/bamboo-serving-tray madeOf material/wood` → unknown. The graph does not record the tray as made of wood, but no rule says a product has exactly one material, so a missing `madeOf` fact is unknown under the open-world reading, not false. Only `inRange`, with its exactly-one-range policy, can be contradicted. Because Session 7 placed bamboo under plant fibre, the care route for the tray stops at `care-bamboo` and never reaches `care-wood`; had bamboo been put under wood, both notes would be retrieved through a valid path, and the path would not show that the modelling was wrong.

**Index and knowledge in step.** Editing `policy-returns` without a rebuild stops retrieval with `Stale index` (HTTP 503 from the service). Rebuilding changes the corpus fingerprint (`ca422f32` → `2ea01edb`) but not the graph fingerprint. Linking `care-wood` to `material/nonexistent` stops the build. Both checks test form, not meaning: a care note linked to the wrong material that does exist (a ceramic note on `material/glass`) passes the build and the fingerprint check, and only a reviewer would catch it. A rollback must restore the graph, the corpus, the aliases and the index specification as one compatible set: going back to `kg-v1.0` alone would fail the build, because documents such as `supplier-harbour` link to entities first introduced in 1.1.

**Limitations.** Hybrid's perfect main-fixture score comes from 15 questions whose aliases, links and intent patterns were written for the same small domain; on the challenge set the graph route falls to R@3 0.333 because its intent words are a fixed list. An empty result is not evidence of abstention: the graph route is empty on both unanswerable challenge questions but also on answerable ones (c01, c02), so its 2/2 does not mean it knows when to say nothing.

**Environment note.** On macOS, GNU Make 3.81 treats `export R` as setting `R` to empty, which disabled `R ?= hybrid`. The default is now set before the export. Make 4.x on the VM and in CI never showed the problem.
