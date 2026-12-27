---
name: automation-scraping
description: Collect structured data from explicitly authorized APIs, public HTML pages, or browser-visible interfaces; use bounded browser automation, provenance, OCR, and schema checks. Use for data acquisition, not product analytics or QA diagnosis.
---

# Automation and scraping

Playwright est partagé avec `debug-qa`, mais le périmètre est distinct : ici il sert uniquement à acquérir des données autorisées et structurées. `debug-qa` l'utilise pour reproduire et tester le comportement d'une application.

## Invariants testables

1. Chaque collecte déclare les URL/domaines, la finalité, le mode d'accès autorisé, la fréquence et les conditions d'arrêt.
2. Vérifier les conditions applicables, les limites du service et les indications `robots.txt`; ces indications ne constituent pas une autorisation légale.
3. Privilégier API officielle, données exportées et HTML sémantique avant navigation navigateur, OCR ou vision.
4. Toute donnée extraite conserve URL source, date UTC, méthode, statut HTTP et identifiant de collecte.
5. Toute sortie respecte `schemas/extraction.schema.json`; les valeurs absentes restent nulles ou absentes selon le contrat, jamais inventées.
6. Respecter les réponses 429 et `Retry-After`; retries idempotents, bornés et avec backoff/jitter configurables. Ne pas réessayer les refus d'accès.
7. Ne jamais contourner authentification, CAPTCHA, paywall, restrictions d'accès, quotas ou mécanismes anti-abus.

## Workflow

1. Définir les sources autorisées et le schéma de sortie avant la collecte.
2. Déterminer si une API/export existe ; sinon inspecter le HTML public accessible.
3. Pour le navigateur, utiliser Playwright avec contexte isolé, sélecteurs stables, timeout et fréquence définis.
4. Extraire uniquement les champs demandés ; conserver les données brutes utiles et la provenance.
5. Utiliser OCR/vision seulement lorsque le contenu n'est pas disponible sous forme structurée ; conserver la valeur reconnue et la confiance si le moteur les expose.
6. Valider les enregistrements et produire un rapport sur les champs manquants, pages ignorées et erreurs.

## Distinction Playwright

- `automation-scraping` : navigation autorisée, extraction, pagination et collecte structurée.
- `debug-qa` : interactions de test, assertions, reproduction d'un bug, screenshots et traces de diagnostic.
- Une trace de test n'est pas un export de données ; un extracteur n'est pas un test E2E.

## Critères de Done

- L'export est lisible et respecte `schemas/extraction.schema.json`.
- Chaque enregistrement possède une provenance exploitable.
- Les limites de fréquence et les erreurs HTTP sont consignées.
- Aucun mécanisme de protection ou restriction n'a été contourné.
- Les éléments incomplets ou non vérifiés sont signalés explicitement.

## Contrats et fichiers

- Contrat d'extraction : `schemas/extraction.schema.json`.
- Exemple : `fixtures/extraction.example.json`.
- Validation locale : `node scripts/validate-extraction.mjs <export.json>`.
- Le navigateur et ses sélecteurs restent propres au site cible et doivent être testés sur la version réellement accessible.

## Limites et délégation

- REFUSE tout contournement de CAPTCHA, authentification, paywall, limitation ou système anti-abus.
- REFUSE les rotations d'identité/fingerprint ou les techniques destinées à masquer l'automatisation.
- REFUSE l'interprétation marketing des métriques : délègue à `growth-content` après export normalisé.
- REFUSE le diagnostic d'une application testée : délègue à `debug-qa`.
- REFUSE l'invention de champs absents ; conserve l'absence dans l'export.
