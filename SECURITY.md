# Sécurité

## Signaler une faille

N'ouvrez pas d'issue publique. Utilisez le [signalement privé GitHub](https://github.com/morgeek/HA-Plugin-pour-Eau-du-Grand-Lyon/security/advisories/new), en précisant la version de l'intégration et de Home Assistant, et comment reproduire le problème.

Seule la dernière version publiée reçoit des correctifs.

## Vos identifiants

- L'email et le mot de passe du portail sont stockés par Home Assistant dans sa configuration locale (`.storage`), comme pour les autres intégrations. Ils ne sont envoyés qu'au portail Eau du Grand Lyon.
- Le fichier de diagnostics masque l'email, le mot de passe et les références de contrat. Relisez-le tout de même avant de le joindre à une issue.
- Ne publiez jamais votre mot de passe, votre email ou votre numéro de contrat dans une issue, une pull request ou un commit. Si cela arrive, changez votre mot de passe : supprimer le message ne suffit pas.
