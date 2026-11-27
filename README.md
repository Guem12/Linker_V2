# 🤝 Linker — Plateforme de mise en relation Clients / Prestataires

## 📌 Description du projet
**Linker** est une plateforme SaaS complète de mise en relation entre clients et prestataires de services (freelances, artisans, professionnels).
Elle permet aux clients de publier des demandes, de trouver des experts géolocalisés et qualifiés, et offre aux prestataires une vitrine professionnelle pour proposer leurs services, gérer leurs devis et développer leur activité.

---

## ⚙️ Fonctionnalités Principales

### 👤 Espace Client
- **Gestion de Profil :** Création de profil, avatar, paramètres personnels.
- **Demandes de Service (Appel d'offres) :** Création détaillée de demandes de services avec budget et description.
- **Recherche Avancée :** Filtrage des prestataires et des offres par mots-clés, catégories, sous-catégories et localisation géographique (Régions / Quartiers).
- **Comparaison de Prestataires :** Outil dédié permettant de comparer côte à côte plusieurs prestataires (compétences, tarifs, notes) avant de faire un choix.
- **Missions en cours :** Suivi des missions, de l'assignation jusqu'à l'achèvement.
- **Propositions & Devis :** Réception, comparaison et acceptation ou refus des propositions soumises par les prestataires.
- **Favoris :** Ajout de prestataires en favoris pour créer des carnets d'adresses.
- **Avis et Notations :** Système de notation sur 5 étoiles et commentaires détaillés une fois la mission terminée.
- **Paiements & Portefeuille (Wallet) :** Gestion des fonds, paiements sécurisés avec escrow et suivi des transactions financières.

### 🧑‍💼 Espace Prestataire (Pro)
- **Profil Professionnel :** Vitrine personnalisable avec bio, expériences et badge de vérification de profil.
- **Portfolio :** Ajout de réalisations (images, descriptions) pour illustrer la qualité du travail passé.
- **Gestion des Compétences :** Ajout de compétences techniques spécifiques classées par niveaux d'expertise.
- **Offres de Services (Packagés) :** Création de services standardisés prêts à l'achat avec prix fixes, délais et images dédiées.
- **Gestion des Propositions :** Réponse ciblée aux appels d'offres des clients via la création de devis sur mesure.
- **Abonnements (Plans Premium) :** Souscription à différents niveaux d'abonnements pour bénéficier de plus de visibilité et d'avantages pro.
- **Statistiques & Tableau de bord :** Suivi analytique des vues du profil, des revenus générés et des missions accomplies.

### 💬 Communication & Suivi
- **Messagerie Interne :** Conversations directes entre clients et prestataires (WebSocket temps réel) avec présence en ligne type WhatsApp.
- **Système de Notifications :** Alertes in-app temps réel via WebSocket pour les nouveaux messages, statuts de devis, rappels, etc.
- **Journal d'activité (Activity Log) :** Historique détaillé des actions menées sur la plateforme.

### 🛠️ Administration & Modération
- **Modération des utilisateurs et contenus :** Signalements (Reports) de profils abusifs et gestion de litiges (IssueReports).
- **Gestion du Catalogue :** Hiérarchie stricte des Catégories et Sous‑catégories de métiers.
- **Supervision Financière :** Suivi global des paiements, portefeuilles virtuels, escrow et abonnements.

---

## 🏗️ Architecture technique

| Composant | Technologie |
|-----------|-------------|
| **Backend** | Django 5.2 (Python 3.11) |
| **Base de données** | PostgreSQL en production — **SQLite en local** (`db_debug.sqlite3`, mode WAL) si `DATABASE_URL` est absente |
| **Stockage médias** | Disque local (`media/`) en développement |
| **Frontend** | Templates Django, Bootstrap 5, FontAwesome 6, JS natif, CSS modulaire (glassmorphism, animations UI) |
| **Mobile & PWA** | PWA (Service Worker `/sw.js`, manifeste) + **Capacitor 7** (projets natifs `android/` et `ios/`) |
| **Notifications Push** | **Firebase Cloud Messaging (FCM)** via `firebase-admin` + `PushDevice` (`services/push_service.py`) |
| **Fichiers statiques** | WhiteNoise (compression Gzip/Brotli + cache busting) |
| **Temps réel** | Django Channels (WebSocket) servi en ASGI par `runserver` (`daphne` dans INSTALLED_APPS), layer InMemory |
| **Cache / Sessions** | `django-redis` si Redis est disponible, sinon cache mémoire du process (aucune dépendance requise en dev) |
| **Tâches de fond** | Celery en mode **EAGER** par défaut : les tâches s'exécutent inline, sans worker ni Redis. En production, `CELERY_TASK_ALWAYS_EAGER=False` + worker dédié |
| **Emails** | Développement : écrits en fichiers `.eml` dans `sent_emails/` (liens de réinitialisation lisibles). Production : SMTP (`MAIL_*`) |

---

## 🚀 Lancement en développement local

> En développement, **aucune variable d'environnement n'est obligatoire** : SQLite, emails en fichiers et Celery inline fonctionnent sans configuration.

1. Cloner le dépôt et activer l'environnement virtuel (`requirements.txt` est calé sur le `.venv` du projet) :
   ```bash
   python -m venv .venv
   source .venv/bin/activate        # Linux / macOS
   .venv\\Scripts\\activate           # Windows
   ```
2. Installer les paquets :
   ```bash
   pip install -r requirements.txt
   ```
3. (Optionnel) Copier `.env.example` vers `.env` et ajuster les valeurs.
4. Appliquer les migrations :
   ```bash
   python manage.py migrate
   ```
5. Peupler le catalogue de catégories / sous‑catégories (requis pour la recherche et les demandes) :
   ```bash
   python manage.py populate_categories
   ```
6. (Optionnel) Données de démonstration réalistes (utilisateurs, missions, avis…) :
   ```bash
   python manage.py seed_all_data            # ou seed_mali_data / seed_experts
   ```
7. (Optionnel) Créer un superutilisateur pour l'admin :
   ```bash
   python manage.py createsuperuser
   ```
8. Lancer le serveur de développement :
   ```bash
   python manage.py runserver
   ```

Le site est disponible sur http://127.0.0.1:8000. `runserver` sert automatiquement l'ASGI (WebSockets `/ws/notifications/` et messagerie fonctionnent sans configuration supplémentaire).

---

## 🧰 Commandes utilitaires

| Commande | Rôle |
|----------|------|
| `python manage.py backup_db` | Sauvegarde cohérente de la base SQLite locale dans `backups/` (à lancer avant tout nettoyage en base) |
| `python manage.py auto_process_withdrawals` | Finalise les retraits auto‑approuvés (équivalent local de la tâche Beat) |
| `python manage.py auto_validate_deliveries` | Valide les livraisons en attente > 7 jours et libère les fonds escrow |
| `python manage.py cleanup_old_notifications` | Purge les anciennes notifications |
| `python manage.py populate_categories` | Peuple le catalogue de catégories / sous‑catégories |

Tâches planifiées (Celery Beat en production) : purge des sessions, relances d'échéances de missions, digests quotidiens, annulation des transactions bloquées, libération automatique des escrow, traitement des annulations bilatérales.

---

## 📱 Application Mobile (PWA + Capacitor + Firebase Push)

Linker combine une **PWA** (installable depuis le bouton du footer sur navigateur compatible) et un conteneur natif **Capacitor 7** (`android/` et `ios/`) relié au serveur Django.

### Prérequis & synchronisation
```bash
npm install
npx cap sync
```

Par défaut, [capacitor.config.js](capacitor.config.js) pointe vers `https://linker.app`. Pour cibler un serveur local pendant le développement avant un build :
```powershell
$env:CAPACITOR_SERVER_URL="http://10.0.2.2:8000"
npx cap sync
```

### Build Android (`.apk`)
```powershell
cd android
.\gradlew.bat assembleDebug
```
- L'APK est généré dans `android/app/build/outputs/apk/debug/app-debug.apk`.
- Capacitor 7 requiert **JDK 21** (configuré dans `android/gradle.properties` via `org.gradle.java.home`).

### Build iOS (`.ipa`)
> Sur iOS, le format installable est un **`.ipa`** (pas un `.apk`) et sa compilation exige **macOS + Xcode + CocoaPods** (en local sur Mac ou via le workflow cloud GitHub Actions inclus).

**Option 1 — Cloud macOS via GitHub Actions (sans posséder de Mac) :**
1. Pousser la branche sur GitHub, puis ouvrir l'onglet **Actions > Build iOS IPA (macOS Cloud) > Run workflow**.
2. Saisir l'URL serveur (`https://ton-domaine.com`) et choisir :
   - `unsigned` : génère `Linker-unsigned.ipa` (sans compte Apple Developer, testable via Sideloadly / AltStore).
   - `signed` : génère `Linker-signed.ipa` pour TestFlight / Ad Hoc (requiert les secrets GitHub `APPLE_BUILD_CERTIFICATE_BASE64`, `APPLE_P12_PASSWORD`, `APPLE_PROVISION_PROFILE_BASE64`, `APPLE_TEAM_ID`).
3. Télécharger l'artefact `linker-ios-ipa`.

**Option 2 — En local sur Mac :**
```bash
npx cap sync ios
cd ios/App && pod install
npx cap open ios   # Puis Product > Archive dans Xcode pour exporter l'.ipa / TestFlight
```

### Notifications push Firebase (FCM)
- **Android** : `android/app/google-services.json`
- **iOS** : `ios/App/App/GoogleService-Info.plist` (à lier au target `App` dans Xcode + activer la capacité *Push Notifications*)
- **Backend Django** : définir `FIREBASE_CREDENTIALS_PATH` (ou `FIREBASE_CREDENTIALS_JSON`) vers la clé de compte de service Firebase Admin (jamais commitée). Chaque création de `Notification` déclenche l'envoi FCM asynchrone vers les `PushDevice` actifs de l'utilisateur.

---

## ✅ Tests

```bash
python manage.py test                         # suite complète (SQLite dédiée db_test.sqlite3)
python manage.py test core.tests_pwa_capacitor # tests PWA, Capacitor et FCM
python manage.py check                        # vérification de la configuration
```

---

## ☁️ Variables d'environnement

Voir [`.env.example`](.env.example) pour la liste commentée complète. Les principales :

| Variable | Défaut (dev) | Rôle |
|----------|--------------|------|
| `DEBUG` | `True` | **`False` obligatoire en production** (cookies sécurisés, SMTP réel, collectstatic requis) |
| `SECRET_KEY` | clé de dev | Clé secrète Django — en générer une unique en production |
| `ALLOWED_HOSTS` | `linker.app,www.linker.app,127.0.0.1,localhost` | Domaines autorisés (séparés par des virgules) |
| `DATABASE_URL` | *(vide → SQLite)* | `postgresql://user:password@host:port/dbname` |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Redis pour cache/Celery (facultatif en dev) |
| `CELERY_TASK_ALWAYS_EAGER` | `True` | `False` en production pour utiliser un worker Celery |
| `MAIL_HOST` / `MAIL_USERNAME` / `MAIL_PASSWORD` | *(vide)* | SMTP réel activé quand `DEBUG=False` ou identifiants présents |
| `SITE_URL` | `http://127.0.0.1:8000` (dev) / `https://linker.app` (prod) | URL de base (liens dans les emails) |
| `FIREBASE_CREDENTIALS_PATH` | *(vide)* | Chemin vers la clé JSON du compte de service Firebase Admin |
| `FIREBASE_CREDENTIALS_JSON` | *(vide)* | Contenu JSON brut de la clé Firebase Admin (utile en prod) |

---

## 🌿 Workflow Git

La stratégie de branches (`main` + `develop`, branches `feature/`, `bugfix/`, `hotfix/`, releases via PR) est décrite dans [GIT_WORKFLOW.md](GIT_WORKFLOW.md).

---

## 3.2.3 Algorithme de recommandation et disponibilité

**Recommandation**
- Le projet ne possède plus de fonction `calculate_pertinence_score` ni de classe de recommandation ; la section « Classes de recommandation supprimées » (ligne 474 du fichier `services/client_views.py`) indique que l’algorithme a été retiré.
- Le modèle **`ProviderProfile`** (dans `accounts/models.py`) conserve les champs nécessaires : `competences`, `competence_principale`, `quartier`, `region_obj`, `experience_years`, `categorie_experience`, `taux_succes` et `reputation_score` (ce dernier n’est pas utilisé).
- Aucun calcul pondéré (45 % compétences, 25 % localisation, 20 % expérience, 10 % taux de succès) n’est effectué aujourd’hui. Si un score de pertinence doit être ré‑activé, il faut ré‑implémenter `calculate_pertinence_score` en combinant ces champs selon les poids indiqués.

**Disponibilité**
- Le champ **`disponibilite`** de `ProviderProfile` (choices : `immediate`, `3jours`, `1semaine`, `devis`) est bien présent.
- Le filtre **`ProviderFilter`** (`services/filters.py`) expose ce champ :
```python

disponibilite = django_filters.ChoiceFilter(
    choices=ProviderProfile._meta.get_field('disponibilite').choices,
    field_name='provider_profile__disponibilite',
    label="Disponibilité",
    empty_label="Toutes les disponibilités"
)
```
  Les clients peuvent ainsi filtrer les prestataires selon les valeurs « Immédiate », « Dans 3 jours », « Dans 1 semaine » ou « Sur devis ».

**Horaires préférés**
- Le champ **`horaires_preferes`** existe mais n’est pas intégré au filtre ; il reste donc non exploité comme critère de recherche, conformément à la description actuelle.

> **En résumé** : le README reflète maintenant la réalité du code — la logique de score de pertinence a été retirée, le filtrage par disponibilité est présent, et les horaires préférés restent non utilisés. Si vous décidez de ré‑introduire le calcul de score, il suffit d’ajouter la fonction manquante et de l’appeler depuis la vue de comparaison des prestataires.

---

## 📄 Licence

MIT License – voir le fichier [LICENSE](LICENSE) pour plus de détails.
