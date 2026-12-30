# Contribuer

Les corrections, idées et [signalements de bugs](https://github.com/morgeek/HA-Plugin-pour-Eau-du-Grand-Lyon/issues/new/choose) sont les bienvenus. Pour une faille de sécurité, suivez plutôt [SECURITY.md](SECURITY.md).

## Lancer les tests

```bash
pip install -r .github/requirements/tests.txt
ruff check custom_components/eau_grand_lyon/ tests/ tests_ha/ scripts/
ruff format custom_components/eau_grand_lyon/ tests/ tests_ha/ scripts/
pytest tests                       # tests unitaires (Home Assistant simulé)
```

Les tests dans un vrai Home Assistant demandent Python 3.14 et, de préférence, un environnement virtuel séparé :

```bash
scripts/install_ha_tests.sh
pytest tests_ha
```

## Proposer une modification

- Partez de `main` et ouvrez la pull request vers `main`.
- Ajoutez un test qui échoue sans votre correctif.
- Décrivez le changement dans `CHANGELOG.md`, sous « Non publié », sans changer la version du manifest.
- N'ajoutez aucune donnée réelle : ni email, ni mot de passe, ni numéro de contrat, y compris dans les tests et les captures d'écran.
- Conservez les `unique_id` et les identifiants de statistiques existants : les changer ferait perdre l'historique des utilisateurs.

## Publier une version

Une version regroupe plusieurs changements : une pull request ne change pas la version à elle seule.

1. Changez `version` dans `custom_components/eau_grand_lyon/manifest.json` et renommez la section « Non publié » de `CHANGELOG.md` avec ce numéro et la date.
2. Fusionnez la pull request. Une fois les tests passés sur `main`, la release GitHub et son tag sont créés automatiquement, avec les notes du CHANGELOG.
