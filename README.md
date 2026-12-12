# Social by Horvyn for Claude

[Français](#français) · [English](#english)

---

## Français

### Ce que c'est

Ce paquet ajoute Social by Horvyn à votre application Claude. Vous tapez `/horvyn:post`, et Claude
vous propose des idées de posts Instagram pour vos clients, puis écrit le post (accroche, légende,
visuel) avec les instructions de l'application Social by Horvyn elle-même. Quand le post vous
plaît, Claude l'enregistre en brouillon dans le calendrier de l'application.

Claude ne publie jamais rien sur Instagram : c'est vous qui publiez.

### Ce qu'il vous faut

- Un compte Social by Horvyn avec un abonnement actif.
- L'application Claude, avec un abonnement Claude payant qui donne accès à l'onglet **Code**.

### Installer (une seule fois)

1. Dans l'application Claude, ouvrez **Customize**, puis **Plugins**.
2. Choisissez **Add**, puis **Add marketplace**, et tapez : `horvyn/social-by-horvyn`
3. Installez le plugin **horvyn** (Social by Horvyn).
4. Activez **Sync automatically** pour ce marketplace. Vous recevrez ainsi chaque amélioration sans
   rien faire. Sans cela, il faudra cliquer de temps en temps sur **Check for updates**.

Si vous aviez déjà ajouté à la main un connecteur vers `https://social.horvyn.com/api/claude`,
supprimez-le : le paquet apporte le sien, et deux connecteurs vers la même adresse se gênent.

### Écrire votre premier post

1. Ouvrez l'onglet **Code** de l'application Claude.
2. Tapez `/horvyn:post`.
3. La première fois, Claude vous demande de vous connecter : utilisez votre compte Social by Horvyn.
   Si Claude vous dit que le connecteur n'est pas branché, tapez `/mcp`, choisissez
   `social-by-horvyn` et connectez-vous.
4. Dites pour quel client, puis demandez des idées ou décrivez le post que vous voulez.
5. Demandez autant de changements que vous voulez, puis dites à Claude de l'enregistrer.

---

## English

### What it is

This package adds Social by Horvyn to your Claude application. You type `/horvyn:post`, and Claude
proposes Instagram post ideas for your clients, then writes the post (hook, caption, visual) with
the Social by Horvyn app's own instructions. When you like the post, Claude saves it as a draft in
the app's calendar.

Claude never publishes anything to Instagram: you publish.

### What you need

- A Social by Horvyn account with an active subscription.
- The Claude application, with a paid Claude plan that gives access to the **Code** tab.

### Install (once)

1. In the Claude application, open **Customize**, then **Plugins**.
2. Choose **Add**, then **Add marketplace**, and type: `horvyn/social-by-horvyn`
3. Install the **horvyn** plugin (Social by Horvyn).
4. Turn on **Sync automatically** for this marketplace. You then get every improvement without doing
   anything. Without it, click **Check for updates** from time to time.

If you had already added a connector to `https://social.horvyn.com/api/claude` by hand, remove it:
the package brings its own, and two connectors to the same address get in each other's way.

### Write your first post

1. Open the **Code** tab of the Claude application.
2. Type `/horvyn:post`.
3. The first time, Claude asks you to log in: use your Social by Horvyn account. If Claude says the
   connector is not connected, type `/mcp`, choose `social-by-horvyn` and log in.
4. Say which client, then ask for ideas or describe the post you want.
5. Ask for as many changes as you like, then tell Claude to save it.
