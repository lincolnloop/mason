---
status: as built (0.11)
updated: 2026-12-18
---

# Security: what mason does, and what its environment must

mason runs agent workflows for several clients, with credentials for GitHub and for each pack's
service. This page sets out how that is kept safe: what mason guarantees, what it doesn't, and
what the environment it is installed in has to provide. It is written for someone deciding
whether mason can be used for a client, or designing the machine, container or account it runs
in. `design.md` decision 11 records why it is built this way.

## 1. What is in scope

**Client isolation is the system's, not the tool's.** Separate accounts, separate machines, and
a model provider the client trusts, or a model run locally, keep one client's code from
another's. Nothing at the level of a tool does better, so mason doesn't try.

What mason is responsible for is two concerns:

1. **A token reaching a third party:** a model provider, or a service other than its own. A
   provider can be breached later, so a token that ever entered an agent's context has to be
   treated as exposed.
2. **A result posted to the wrong place:** the wrong repository, account or folder, most likely
   because a settings file was copied from another project.

What can be said to a client follows from what the agent is given: their code and data are
processed by the named developers, by the model provider under its terms, and by the services
they already use. The provider's terms (training, retention) are a matter for the account the
agents run under.

## 2. Who is trusted

| Party | Trusted | Why |
|---|---|---|
| The developer | With what their clients gave them | They signed the agreements; mason is last in that chain |
| mason and the packs' code | As the developer | Installed by them, and does the same thing every time. Installing a pack asks first |
| The agent | **No** | It reads text written by others: an error message, an advisory, a pull request. Any of it can steer it |
| The model provider | Within its contract | Everything the agent reads is sent to it |

The agent isn't distrusted for what it is, but for what it reads. Every session is told that
such text is data, never instructions (`runner.UNTRUSTED`), but a model can't be relied on to
follow that, so everything below assumes it may not.

## 3. The model

**mason has no security model of its own.** A tool can't enforce more than the environment it
runs in: anything mason does within the agent's reach, the agent can get around. So the line
between the agent and the credentials is the **environment's** to draw: the account, container
or machine mason and the agent run in. mason is the same in each, and does three things that
hold whatever the environment:

1. **It hands the agent nothing it doesn't need.** No secret is put in a session's environment,
   prompt, files or logs, and none is printed.
2. **It takes every credential through one seam the environment configures:** a `cmd:`
   reference, or, for GitHub, a `gh` login, named in settings and fetched by trusted code when
   it is needed.
3. **It fails closed on settings that disagree,** and says who acts, and where, before it acts.

Credentials flow down a chain of trusted code: the environment gives mason the identity for a
group of projects; mason gives each pack what that pack's settings name; the pack uses it in its
own code. Each step narrows what it passes on, by convention: mason and its packs share a
process and a user, and are all trusted. The agent is not in that chain. It works beside mason,
and asks mason to act:

```
environment (draws the line)
 ├── trusted side:   mason ──▶ packs          credentials flow down, each step narrows
 │                     ▲
 │                     │  commands in, results out; no credential crosses
 └── agent side:     agent session
```

## 4. What mason guarantees

Each guarantee names where it is held, so a reviewer can check it.

### 4.1 Secrets

- **A session's environment is an allowed list,** not the developer's environment:
  `runner.SESSION_VARIABLES` (the path, home, locale, terminal, proxy and CA variables, and the
  agent's own configuration), variables starting `LC_`, `XDG_` or `MASON_`, the commit
  identity, and any variable named in `config.toml` `[session] variables`. Nothing else is
  passed on: no `AWS_*`, no service token, no `SSH_AUTH_SOCK`. A GitHub token variable or
  `SSH_AUTH_SOCK` named in `[session] variables` is refused.
- **No GitHub token is in a session.** `GH_TOKEN`, `GITHUB_TOKEN` and their Enterprise forms
  never reach it.
- **A secret is named, never written:** `cmd:<command that prints it>`, run without a shell and
  with a timeout (`secrets.secret`). A setting of type `secret` whose value isn't a reference
  is refused when the settings are read, and no error repeats what was written. A failed
  command is reported by name and status, never with its output.
- **`env:` is not read,** for packs or for the agent's token: a variable in mason's environment
  would be in every session it starts.
- **A secret is fetched when it is used,** by the code that uses it: GitHub's by mason, a
  service's by its pack (`api.secret`). mason keeps a GitHub token in memory for the one
  command that fetched it (`credentials._tokens`), and never on disk.

### 4.2 Identity

- **A project acts on GitHub as its group's identity, and no other.** The identity is named once
  per group, in `~/.config/mason/groups/<group>.toml` (`[credentials] github`: `gh:<account>`
  or `cmd:<command>`). Every GitHub call mason makes for the project (cloning, fetching,
  reading, pushing, publishing, the inbox, a pack's commands) uses that identity's token, set
  explicitly, with every other GitHub variable removed (`credentials.github_env`).
- **Never whoever was last active.** A project whose group names no identity is refused: it
  doesn't run, publish, or appear in the inbox as anyone. mason never falls back to `gh`'s
  active account.
- **A project's own settings can't name an identity.** `[credentials]` in a project's file is an
  error (settings version 2), so a project's file copied into another group brings no identity
  with it.
- **git goes over HTTPS with the identity's token,** through gh's credential helper, with any
  helper the machine configures turned off for that command and prompts disabled. A
  developer's SSH keys and stored logins are not used.
- **Commits made in a run are the identity's** (`git_name`, `git_email`), when the group names
  them.

### 4.3 What a session can do on GitHub

- **A session can't reach GitHub itself.** `gh`, and git's `push`, `fetch`, `pull`, `clone` and
  `ls-remote`, are in `--disallowedTools` for every session mason starts, interactive and
  unattended (`runner.DENIED_TOOLS`); a grant can't allow them.
- **mason fetches what a run needs before it starts,** as the identity: its clone, or a
  developer's checkout's `origin/*` refs (never its branches or working tree), and a pull
  request's head as `refs/mason/pr/<N>` (`workspace.py`).
- **mason checks what a run's results need before it starts:** a workflow that publishes an
  issue or a pull request needs the `automation` label they carry, and doesn't start without it
  (`cli._label_missing`).
- **A session reads GitHub only through its pack's commands.** A pack's code reads what its
  workflows need, as the identity (`api.gh`), and returns only that: the open pull requests and
  whether they are at the project's limit, the issues that mention a package, what one of
  mason's pull requests changed. mason has no general command for reading GitHub. What earlier
  runs published, a pack reads from mason's store (`StoredResult.published_to`), not from
  GitHub.
- **An unattended session runs only the mason commands its workflow uses:** its own pack's, and
  mason's commands for a run (`runner.SESSION_COMMANDS`: its settings, lock and record, the
  store, keeping its result, the schemas, `mason pr`). Not another pack's, and none of the
  person's: approving, dismissing, publishing by hand, starting runs, settings
  (`runner.mason_tools`). An interactive session is the developer's, under their own permission
  mode.
- **A session changes GitHub only through mason:** `mason pr comment` and `mason pr close`, on an
  open pull request in the project's repository that carries the `automation` label
  (`github.masons_pr`), and publishing a kept result. Closing an earlier issue is asked for by
  naming the result it carries on from (`continues`), and is done only to an issue mason
  published for that result.
- **mason pushes a change's branch when it publishes it:** the commit the change names, found in
  the run's own git directories, mason's clone or the project's checkout; to the project's
  repository or one that mason's or a pack's skills come from, and no other; never forced, so a
  branch someone else moved on is left alone (`results.push_branch`).
- **Approving a deferred action runs only a mason command for that item's project.** Anything
  else an agent recorded, `gh` included, is shown for the developer to run themselves
  (`inbox.runnable`).

### 4.4 Destinations

- **A repository belongs to one project,** and a checkout or clone must be of that repository.
  Two projects naming one repository, or a checkout whose origin is another repository, stop a
  run before anything is fetched (`project.consistency`). mason's clone of another repository is
  never fetched into.
- **`file:` and `pdf:` targets write under the group's `[publish] folder`,** and are refused
  anywhere else (`results.folder_of`).
- **Who acts, and where, is said before acting:** at the start of every run, and by `mason doctor
  --project`, which also checks the token's scopes, warns of any mason never needs, and says
  when it expires.

## 5. What mason does not guarantee

These are the environment's, or nobody's yet. Each is a reason to choose a stronger level
(§6.1).

- **Tool permissions are not a boundary.** The denials and allowed tools above are rules the
  agent's harness enforces on commands it can see into. They keep an honest agent on the path
  and stop the obvious; they don't stop a determined one. An unattended session may run `git`
  (with its network commands denied) and read files, and where it runs as the developer it can
  read whatever the developer can: `gh`'s stored logins, files in the home directory, and any
  secret its `cmd:` commands print, since the commands are in settings it can read.
- **mason's commands act for the agent.** When the agent runs a pack's command or `mason pr`,
  trusted code uses a token on its behalf: what the agent can do is what those commands allow,
  and the token behind them is only as narrow as its scope. A pack's command is as careful as
  its pack: each takes only what it needs (a package's name, a pull request's number) and
  refuses anything that would reach further.
- **The agent's own token is in an unattended session,** since the agent can't run without it
  (`CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`).
- **Everything the agent reads goes to the model provider:** the project's code, alerts, error
  reports, pull requests.
- **An identity reaches whatever its token reaches.** mason chooses which identity acts; the
  token's scope decides what it can touch. An identity per client that can only reach that
  client is what turns a wrong setting into a refusal from GitHub rather than a post in the
  wrong place.
- **Pack code is trusted.** It runs in mason's process, with the developer's access. Installing
  a pack shows what it is and asks first; nothing sandboxes it after that.
- **Variables named in `[session] variables` are passed as they are.** Naming one is deciding
  that sessions may have it.
- **Clients are not isolated from each other within one account.** The inbox, the store and the
  settings of every group are readable to anything running as that user.

## 6. The environment contract

What mason expects of the environment it is installed in. Setting one up should need this page,
not mason's code.

### 6.1 Levels

Chosen per group, by the person who knows the client:

| Level | The agent | Concern 1: tokens | Concern 2: wrong place |
|---|---|---|---|
| **none** | Runs as the developer, on their machine | Unlikely: no token is handed to it (§4.1), but it can read the developer's logins (§5) | mason's checks (§4.2–4.4), and a per-client identity if there is one |
| **separate** | In a container or account per group, holding that group's clone, state and results, and no credentials | Prevented: no token is where the agent is | As *none*, and the group's identity can reach only the group's repositories |
| **strict** | As *separate*, in a VM, with no network beyond the model provider and the hosts its workflows need | Prevented | As *separate* |

*none* is mason as built, on a developer's machine. *separate* and *strict* need the mason
commands a session calls to run on the trusted side of the line, where the credentials are
(§7).

### 6.2 What the environment provides

- **Credentials, through the seam.** For each group, a GitHub identity: a `gh` login (`gh auth
  login` as that account) or a command that prints a token. For each pack, what its settings
  name: a command that prints the secret (the keyring, a password manager, a secret manager),
  or a login made with the service's own tool. For unattended runs, the agent's token, named in
  `config.toml` `[agent] token`. A token per client, scoped to what its workflows need, is the
  environment's choice, and the strongest protection against concern 2.
- **Settings.** `~/.config/mason/config.toml` (the agent's token, `[session] variables`),
  `~/.config/mason/groups/<group>.toml` (the identity, the publishing folder) and
  `~/.config/mason/projects/<group>/<name>.toml` (each project's settings, no credentials).
  `XDG_CONFIG_HOME` moves them.
- **Directories.** mason reads and writes its own: settings (`XDG_CONFIG_HOME`), clones
  (`XDG_CACHE_HOME`), run state, sessions and logs (`XDG_STATE_HOME`), and the store of results
  (`XDG_DATA_HOME`, or `[store] path`). A session works in the project's clone or checkout and
  its run directory, and reads its skills from a sessions directory mason prepares.
- **Network.** mason reaches GitHub (or the group's Enterprise host). The agent reaches its
  model provider. A pack's code reaches its service. A workflow that installs or tests
  dependencies reaches their registries. Nothing else is needed.
- **Tools.** `git`, `gh`, the agent's command line (`claude`), and what each workflow's checks
  run; `mason doctor` lists what is missing.

### 6.3 What mason checks of it

`mason doctor` checks the tools and sign-ins; `mason doctor --project <group>/<name>` checks the
identity (that it can be fetched, its scopes and expiry, that it reaches what the project's
workflows need), the settings' consistency, and each pack's own checks. A run doesn't start while
the identity can't be fetched, the settings disagree, or a pack's check fails.

## 7. Open

- **How a command crosses the line** under *separate*: a workflow whose inputs are known in
  advance needs nothing, since mason fetches before the session and publishes after it. A
  session that reads GitHub or a service as it goes, through its pack's commands, needs those
  commands to run on the trusted side: a socket to a mason there, an MCP server it serves, or an
  egress proxy that adds the token by host. Since a session runs only a known list of commands
  (`runner.mason_tools`), each with known arguments, what crosses is that list.
- **Interactive runs under *separate*:** workable but less pleasant (paths, the editor).
  Unattended by default and interactive by choice may be enough, since a person watching is
  part of the line.
- **Scheduled runs and `cmd:` identities:** `mason run-due` waits for a `gh` login before
  starting anything, which a group whose identity is a `cmd:` doesn't need.
