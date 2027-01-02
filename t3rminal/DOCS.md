# T3rminal for Home Assistant (unofficial)

T3rminal runs a [T3 Code](https://github.com/pingdotgg/t3code) server on your Home Assistant. You
then use Claude Code and Codex there from T3 Code's desktop, phone and web apps.

**Not affiliated with, endorsed by or maintained by T3 Tools, Inc.** T3 Code and T3 Connect are
their trademarks. For help with T3rminal, [open an issue](https://github.com/owine/ha-t3rminal/issues).

## Before you start

Agents work on your real configuration. With the options as they come, they can:

- read, change and delete everything in `/config` and `/share`, except what the options below protect
- control Home Assistant as an administrator, through the "Home Assistant tools"

They ask you before they act, unless you choose otherwise in T3 Code. **Make a backup of Home
Assistant first.**

## Set up

1. Look at the options on the "Configuration" tab. The defaults are the careful choice, apart from
   "Home Assistant tools", which is on.
2. Start the app and open its page: select "Open web UI", or turn on "Show in sidebar". Only
   administrators can open it.
3. Choose how your devices reach T3 Code:
   - **T3 Connect** is the easiest and works from anywhere. Select "Connect" on the page and sign in
     with your T3 account. Do this before the first agent works.
   - **Your own way**, such as Tailscale, a reverse proxy or your home network: see below.
4. In a T3 Code app, open the environment "Home Assistant" and sign in to Claude Code or Codex.

Your configuration folder is there as a project.

## Options

Restart the app after you changed an option.

### What agents may read

| Option | What it opens |
|---|---|
| Access to secrets.yaml | `secrets.yaml` in any folder, and `*.pem` and `*.key` files at the top of `/config` |
| Access to .storage | Home Assistant's `.storage` folder, with sign-in tokens and the credentials of your integrations |
| Access to databases | `*.db` files at the top of `/config`, such as the history |
| Access to other apps' folders | The configuration folders of all your other apps, in `/app_configs` |

With `full`, agents can do everything there. With `none`, they cannot read or change what is in them.
They can still delete or replace the first three, because they may change the folder around them.

**Other apps' folders** often hold passwords under names that T3rminal does not know. Only
`secrets.yaml` and files with access for their owner alone stay closed. Agents can also change what
those apps do. To work there, add `/app_configs` or a folder in it as a project in T3 Code. The files
get an access list and look writable for their group, which a strict program may dislike. If an app has
trouble afterwards, set the option to `none` and use the commands under "Uninstall".

### What agents may do

**Home Assistant tools** gives agents [ha-mcp](https://github.com/homeassistant-ai/ha-mcp), which
sees and controls Home Assistant as an administrator. While it is on, the options above are no firm
barrier: these tools can reach much of the same by other ways. They can also restore an old backup of
T3rminal, which brings back the options it had then. Turn it off if you do not trust what your agents
work on.

**Home Assistant command** gives agents the `ha` command, which also works while Home Assistant is
down.

- *They can* read all logs and the options of your other apps, which often hold passwords. They can
  install and remove apps, also ones that ask for full access to the machine. They can make, restore
  and delete backups, and shut the machine down.
- *They cannot* change or stop T3rminal, change any app's options or Protection mode, restore a whole
  backup, copy backups in or out, or add or change network drives.

The log names every change made this way. In Codex's `workspace-write` mode, its own sandbox blocks
`ha`, so Codex has to ask you to run it outside.

Two options give agents the AI tools that Home Assistant knows, also those of other apps, such as
ESPHome Device Builder. Both need this once, in Home Assistant under Settings, Devices & services:

1. An app with an MCP server of its own shows up there as discovered, under "Model Context Protocol".
   Add it.
2. Add the integration "Model Context Protocol Server".

**AI tools of single apps** is the better choice for a few apps. Enter their names as you see them under
"Model Context Protocol", such as "ESPHome Device Builder", and restart the app. If a name is wrong, the
app's log lists the right ones. Each app becomes an MCP server of its own in T3 Code, such as
"esphome-device-builder". What you choose in the options of "Model Context Protocol Server" does not
matter here, "Read-only" included: agents get all tools of the apps you name.

**Home Assistant's MCP servers** gives agents everything that Home Assistant shares, as the one MCP
server "home-assistant". At first that is more than 50 tools, so turn off "Expose all AI tools" in the
options of "Model Context Protocol Server" and choose. You can leave out "Device control" and "Home
Assistant" if "Home Assistant tools" is on here: they offer much the same. The choice is for everyone who
uses Home Assistant's MCP server, so keep what your other programs need. If one of those you chose is
missing, such as because its app was not running when Home Assistant started, Home Assistant refuses all
of them with "API … not found" until it is back.

*The file options do not limit these tools.* ESPHome's, for example, can read and change its own
`secrets.yaml`, and install firmware. Name only apps whose tools you trust your agents with.

The log names each tool that an agent used, without its details. Home Assistant ends a request to
another app after 30 seconds. ESPHome compiles and installs in the background, so that works.

### How devices reach T3 Code

**T3 Code for other apps** lets your other apps reach T3 Code, such as the Tailscale app. Your home
network cannot.

**Address of T3 Code** is where your devices find it, for pairing from the app's page. It opens
nothing by itself.

**Port 3773**, under "Network", opens T3 Code to your whole home network, without encryption. Leave
it empty if you do not need that.

T3 Connect needs none of these. Whoever connects another way has to pair first.

### Extra software

**Extra Debian packages** are installed at each start. **Extra Python packages** stay installed, also
when you remove them from the list. Agents can add their own with `pip install`.

## What the protection can and cannot do

It stops agents from reading your secrets by themselves. **It does not contain a hostile agent.** One
could add code to `/config` that Home Assistant runs after a restart. If another program runs Git in
`/config` as root, an agent could also leave a Git hook that runs at the next commit.

**Other files with passwords or keys** are open to agents. To close one, run `chmod 600` on it in a
root shell, such as the SSH app, or `chmod 700` on a folder. It then stays closed, whatever the
options say. With a private `.claude` folder, Claude Code says that its settings did not load.

**To open such a file**, look at "Files agents cannot open" on the app's page. It lists private YAML
files and folders, each with the command that opens it.

**Programs that rely on `umask`** do not get private files in `/config` and `/share`. Set the mode
itself there, as `chmod 600` does.

**If `/config` is a Git repository**, T3 Code saves snapshots of it under `refs/t3`. They leave out
what `.gitignore` lists, so list `secrets.yaml`, `.storage` and other private files there.

**T3's browser** runs on your Home Assistant, so agents can open the web pages of other devices at
home. T3 downloads Chrome for it (130 MB) when the first page is opened.

## Pair a device

This is for devices that do not use T3 Connect.

1. Open the app's page and select "Pair a device".
2. Scan the QR code with T3 Code's app, or copy the link. In the phone app, paste it under Settings,
   Environments, Add Environment, into "Address". On a computer, you can also open the link in a
   browser.

The link works once, for 5 minutes, and gives full control of your agents. Show it to nobody else.

### With Tailscale

You need the [Tailscale app](https://github.com/hassio-addons/app-tailscale) for Home Assistant.

1. Turn on "T3 Code for other apps" here and restart the app.
2. In the Tailscale app's options, give the device a tag under `advertise_tags`, add this service and
   restart that app. A tag changes which of your Tailscale access rules apply to the device.

   ```yaml
   services:
     - name: svc:t3rminal
       target: http://3c37b926-t3rminal:3773
       protocol: https
       port: 443
   ```

   `3c37b926-t3rminal` is this app's host name. It is shown on the "Info" tab, and is different if you
   did not install the app from its own repository.
3. In Tailscale's admin console, turn on MagicDNS and HTTPS certificates, define the service and
   approve the device for it.
4. Enter the service's address as "Address of T3 Code", such as
   `https://t3rminal.<your tailnet>.ts.net`. Restart the app and pair your devices.

**Agents reach other machines in your tailnet** by their address, if `userspace_networking` is off in
the Tailscale app. Limit which ones with Tailscale's access rules. For names such as
`<machine>.<your tailnet>.ts.net`, see "DNS" in that app's documentation: it changes lookups for all
of Home Assistant. Tailscale SSH spares you from giving agents a private key.

### With a reverse proxy

Nobody has tried this with T3rminal yet. Please tell us how it went.

If the proxy is an app on the same Home Assistant, turn on "T3 Code for other apps" and use
`http://3c37b926-t3rminal:3773` as its target, with the host name from the "Info" tab. If it runs on
another machine, open port 3773 instead and use this machine's address. Enter the proxy's address as
"Address of T3 Code".

The proxy must pass on WebSockets. With **Traefik**, T3 Code's own apps also need the header below:
without it, they
[cannot open a WebSocket connection](https://github.com/pingdotgg/t3code/issues/40725).

```yaml
http:
  routers:
    t3rminal:
      rule: Host(`t3.example.com`)
      entryPoints: [websecure]
      middlewares: [t3rminal-https]
      service: t3rminal
      tls: {}
  middlewares:
    t3rminal-https:
      headers:
        customRequestHeaders:
          X-Forwarded-Proto: https
  services:
    t3rminal:
      loadBalancer:
        servers:
          - url: http://3c37b926-t3rminal:3773
```

Think twice before you open this to the internet. Whoever pairs controls your agents.

## Sign in to GitHub

Agents can use whatever you sign in to here. So give them a token for one repository only.

1. On GitHub, go to Settings, Developer settings, Personal access tokens, Fine-grained tokens, and
   make one. Choose "Only select repositories", and allow "Contents" and "Pull requests" to read and
   write. Set an end date.
2. In a terminal in T3 Code, run this, paste the token and press Enter. It is not shown, and is not
   kept in the shell's history.

   ```sh
   read -rs TOKEN && echo "$TOKEN" | gh auth login --with-token && gh auth setup-git; unset TOKEN
   ```

## Backups

**The app stops for some seconds during each backup**, also during the automatic ones of Home
Assistant. Threads continue afterwards.

A backup holds your threads, the app's options, extra Python packages, and the sign-ins to T3
Connect, Claude Code, Codex, GitHub and websites. Encrypt those you store elsewhere. Chrome and
caches are left out.

**To move to another machine:** make a backup of the app and stop it on the old machine. On the new
one, add this app's repository, upload the backup and restore the app from it. Do not run both at
once: they would share one T3 Connect identity.

## Messages in the log

| Message | Meaning |
|---|---|
| `Agents can read and change …`, `Agents can use the ha command` | A reminder of what you turned on |
| `T3 Code will not start, because /config is not protected` | The file rules could not be put in force, so the app stopped. The line before says why |
| `config-access: cannot protect …` | One file or folder could not be handled. Agents may be able to read it, or may not be able to open it |
| `agents can read what this link leads to` | A link with a protected name leads to an open file. Replace it with the file itself |
| `/app_configs is closed to agents: …` | Not everything in other apps' folders could be checked. They stay closed until it can |
| `ha-mcp is not answering`, `core-mcp is not answering` | T3 Code started without waiting. Agents may miss these tools until their next thread |
| `Could not install all of apt_packages`, `could not install all of pip_packages` | A name is wrong, or there was no internet. The app starts without them |
| `T3 Code already has another MCP server of this name` | You added a server in T3 Code that is called like one of this app's. Rename yours and restart the app |
| `Home Assistant has no AI tools called …` | Correct the name in "AI tools of single apps". The line lists the names there are. An app that is not running can be missing |
| `Home Assistant has no MCP server yet` | Add the integration "Model Context Protocol Server" in Home Assistant, see "Options" |
| `[ha] refused: …` | An agent tried something with `ha` that it may not do |
| `another program holds port 7680` | Something took the place of the app's page, so the app stopped. Restart it. If it happens again, look at what your agents run |

## Uninstall

T3rminal gives agents access to your files through access lists, and they stay after you uninstall
it. To remove them, run this in a root shell, such as the SSH app. Keep the slash at the end of each
folder: without it, the commands skip `/config` there, because it is a link.

```sh
apk add acl attr
setfacl -R -P -b /config/ /share/
find /config/ /share/ ! -type l -exec setfattr -x user.t3-app.closed {} + 2>/dev/null
find /config/ /share/ -user 61000 -exec chown -h root:root {} +
```

The second command removes all access lists there. Home Assistant itself uses none.

Then the other apps' folders. These commands remove only T3rminal's entries, because other apps may
have access lists of their own. If T3rminal is still installed, stop it first. It closes the folder
again when it starts. Depending on the SSH app, the folder has one of two names, so you can ignore
"No such file or directory" for the other one.

```sh
find /app_configs/ /addon_configs/ ! -type l ! -perm /077 -exec setfacl -n -x u:61000 {} +
find /app_configs/ /addon_configs/ ! -type l -perm /077 -exec setfacl -x u:61000 {} +
find /app_configs/ /addon_configs/ ! -type l -exec setfattr -x user.t3-app.closed {} + 2>/dev/null
find /app_configs/ /addon_configs/ -user 61000 -exec chown -h root:root {} +
```
