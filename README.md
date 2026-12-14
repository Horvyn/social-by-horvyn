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

1. Dans l'application Claude, ouvrez **Plugins** dans la barre de gauche (l'ancien menu
   **Personnaliser**, ou **Customize** en anglais).
2. Choisissez **Ajouter**, puis **Ajouter une place de marché** et **Ajouter à partir d'un
   référentiel**, et tapez : `horvyn/social-by-horvyn`
3. Ouvrez **Découvrir**, choisissez le plugin **horvyn** (Social by Horvyn) et cliquez sur **Ajouter**.
4. Activez la synchronisation automatique (**Sync automatically**) pour cette place de marché. Vous recevrez ainsi chaque amélioration sans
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

### Faire un carrousel

1. Dans l'onglet **Code**, tapez `/horvyn:carrousel` et dites pour quel client. Canva doit être
   connecté à Claude.
2. La première fois pour un client, Claude lit ses carrousels passés et vous propose ses règles
   (nombre de slides, texte par slide, ponctuation, structure). Rien n'est gardé sans votre « ok »,
   et vous pouvez les changer à tout moment.
3. La première fois, Claude crée aussi le modèle du client dans votre Canva ; vous choisissez la
   police et le bandeau de couleur en quelques clics, depuis un lien.
4. Donnez vos photos ou vidéos, validez la proposition : le carrousel est créé et vérifié dans votre
   Canva.

### Faire un reel

1. Dans l'onglet **Code**, tapez `/horvyn:reel` et dites pour quel client.
2. La première fois sur cet ordinateur, Claude installe les outils du montage (il faut environ 3 Go
   d'espace libre, quelques minutes) : rien à taper, cliquez seulement sur « Autoriser » quand
   Claude le demande.
3. Mettez les vidéos dans le dossier que Claude vous indique.
4. La première fois pour un client, Claude lit ses reels passés et vous propose son style (police,
   couleurs, place des sous-titres) et ses règles, montrés sur une de vos vidéos. Rien n'est gardé
   sans votre « ok », et vous pouvez les changer à tout moment.
5. Validez le plan, et récupérez trois fichiers : le reel avec texte, le même sans texte, et les
   sous-titres pour CapCut.

Vos vidéos ne sont jamais envoyées en ligne. Claude voit seulement quelques petites images fixes et
les paroles écrites, pour préparer le montage.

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

1. In the Claude application, open **Plugins** in the left sidebar (the former **Customize** menu).
2. Choose **Add**, then **Add marketplace** and **Add from a repository**, and type:
   `horvyn/social-by-horvyn`
3. Open **Discover**, choose the **horvyn** plugin (Social by Horvyn) and click **Add**.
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

### Make a carousel

1. In the **Code** tab, type `/horvyn:carrousel` and say which client. Canva must be connected to
   Claude.
2. The first time for a client, Claude reads its past carousels and proposes its rules (number of
   slides, text per slide, punctuation, structure). Nothing is kept without your « ok », and you can
   change them at any time.
3. The first time, Claude also makes the client's template in your Canva; you choose the font and
   the colour band in a few clicks, from a link.
4. Give your photos or videos and approve the proposal: the carousel is built and checked in your
   Canva.

### Make a reel

1. In the **Code** tab, type `/horvyn:reel` and say which client.
2. The first time on this computer, Claude installs the editing tools (about 3 GB of free space
   needed, a few minutes): nothing to type, only click « Allow » when Claude asks.
3. Put the videos in the folder Claude names.
4. The first time for a client, Claude reads its past reels and proposes its look (font, colours,
   where the subtitles sit) and its rules, shown on one of your videos. Nothing is kept without
   your « ok », and you can change them at any time.
5. Approve the plan, and get three files: the reel with text, the same without text, and the
   subtitles for CapCut.

Your videos are never uploaded. Claude only sees a few small still pictures and the spoken words,
written down, to plan the cut.
