# 🌿 Workflow Git — Stratégie de branches (main + develop)

Ce document définit la stratégie de branches utilisée sur le dépôt **Linker_V2**.
Il s'appuie sur un modèle *Git Flow* simplifié, adapté à une plateforme SaaS
avec une seule équipe de développement.

---

## 🗺️ Vue d'ensemble

```
                        ┌─────────────────────────────┐
                        │           main             │  ← Production (stable, déployable)
                        └──────────────┬──────────────┘
                                       │ merge (release / hotfix)
                        ┌──────────────▼──────────────┐
                        │          develop            │  ← Intégration (branche par défaut pour le dev)
                        └──────┬──────────────┬───────┘
                               │              │
                  ┌────────────▼───┐   ┌──────▼──────────┐
                  │ feature/xxx    │   │ bugfix/xxx      │  ← Branches éphémères
                  └────────────┬───┘   └──────┬──────────┘
                               │              │
                               └──► merge ────┘
```

---

## 📌 Branches permanentes

| Branche   | Rôle                                                        | Règles |
|-----------|-------------------------------------------------------------|--------|
| `main`    | Code stable, prêt pour la production.                       | ⛔ Aucun commit direct. Uniquement des fusions (PR) depuis `develop` ou `hotfix/`. |
| `develop` | Branche d'intégration : toutes les fonctionnalités s'y rejoignent. | ⛔ Aucun commit direct de fonctionnalité. Uniquement des fusions de branches éphémères. |

> `develop` est la branche de travail par défaut pour toute nouvelle
> fonctionnalité. Elle est créée depuis `main` et reste toujours à jour avec
> `main` via les fusions de release.

---

## 🌱 Branches éphémères

| Préfixe       | Usage                                                        | Fusionnée vers |
|---------------|--------------------------------------------------------------|----------------|
| `feature/xxx` | Nouvelle fonctionnalité (ex. `feature/notifications-email`)  | `develop`      |
| `bugfix/xxx`  | Correction de bug en développement                            | `develop`      |
| `hotfix/xxx`  | Correction urgente en production                              | `main` **et** `develop` |
| `release/x`   | Préparation d'une mise en production (optionnel)              | `main` **et** `develop` |

### Cycle de vie d'une fonctionnalité

```bash
# 1. Partir de develop (toujours à jour)
git checkout develop
git pull origin develop

# 2. Créer sa branche de fonctionnalité
git checkout -b feature/nom-fonctionnalite

# 3. Commits atomiques + tests
git add <fichiers>
git commit -m "message descriptif"

# 4. Pousser et ouvrir une Pull Request vers develop
git push origin feature/nom-fonctionnalite
```

Une fois la PR revue, validée et les tests verts, elle est fusionnée dans
`develop`. Les branches éphémères sont **supprimées après fusion**.

---

## 🚀 Mise en production

1. Depuis `develop` (stable et testé), fusionner dans `main` via une PR.
2. Sur `main`, créer un tag de version : `git tag v1.0.0`.
3. Déployer depuis `main` (CI/CD).
4. Fusionner en retour dans `develop` pour garder les deux branches synchronisées.

### Correction urgente (hotfix)

```bash
git checkout main
git checkout -b hotfix/bug-critique
# correction + commit
git push origin hotfix/bug-critique
# PR vers main (déploiement immédiat) PUIS PR vers develop (synchronisation)
```

---

## ✅ Règles obligatoires

- **Aucun commit direct** sur `main` ni sur `develop` : tout passe par une
  **Pull Request**.
- **Revue de code** : au moins une validation avant fusion.
- **Tests** : `python manage.py check` et la suite de tests doivent passer
  avant toute fusion.
- **Commits atomiques** : un commit = une intention, message clair en français.
- **Jamais de secret dans le code** : clés API, `SECRET_KEY`, mots de passe
  uniquement dans l'environnement (`.env`, jamais commité).
- **Fichiers générés ignorés** : respecter `.gitignore` (avatars, médias,
  logs, bases SQLite, `.venv/`).

---

## 🖥️ Recommandations GitHub (protection de branche)

- Activer la protection de `main` : *Require pull request reviews*, *Require
  status checks* (tests), *Require branches to be up to date*.
- Marquer `main` et `develop` comme branches **non supprimables**.
- Définir `develop` comme branche par défaut du dépôt.
