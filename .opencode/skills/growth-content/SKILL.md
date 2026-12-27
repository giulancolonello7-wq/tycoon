---
name: growth-content
description: Analyze normalized, pre-exported content metrics, identify cohort-relative outliers, produce short-form scripts and structure offers from supplied evidence. Use for content analysis and editorial generation, never for data collection.
---

# Growth content

Cette skill est strictement hors réseau. Elle consomme uniquement des exports ou jeux de métriques déjà collectés et normalisés par une autre étape.

## Invariants testables

1. Aucun appel réseau, navigateur, API, scraping ou OCR n'est autorisé depuis cette skill ; elle ne lit que les fichiers d'entrée fournis.
2. Chaque métrique possède source, plateforme, période, unité, valeur, identifiant de contenu et cohorte ; comparer uniquement des groupes comparables.
3. Ne jamais comparer des vues absolues entre plateformes, formats, durées ou périodes non comparables sans normalisation documentée.
4. Le score d'outlier est calculé par script sur les données fournies ; les seuils de décision sont des paramètres explicites, jamais des constantes universelles.
5. Une dispersion MAD nulle ou des données insuffisantes produisent un score non classable, pas un outlier inventé.
6. Les scripts ne créent aucune preuve, statistique, témoignage, promesse ou résultat absent des entrées.
7. Toute recommandation éditoriale référence les contenus/métriques qui la motivent ou porte la mention `hypothesis`.

## Workflow

1. Recevoir un export conforme à `schemas/normalized-metrics.schema.json`.
2. Contrôler plateforme, période, unité, cohorte, provenance et valeurs manquantes.
3. Calculer médiane, MAD et score robuste par groupe `platform + cohort + metric + unit`.
4. Classer un contenu uniquement si un seuil explicite est fourni par l'utilisateur ou le projet ; sinon présenter les scores sans étiquette de viralité.
5. Extraire les motifs éditoriaux observables et séparer faits, interprétations et hypothèses.
6. Générer des variantes de hook/script/offre en conservant toutes les preuves et les contraintes de durée communiquées.
7. Exporter le résultat et les paramètres de calcul pour permettre la reproduction.

## Critères de Done

- Entrée normalisée conforme au schéma.
- Aucune source réseau sollicitée par cette skill.
- Scores reproductibles pour les mêmes données et paramètres.
- Les groupes comparés sont explicitement nommés.
- Aucune affirmation factuelle non sourcée ; les hypothèses sont étiquetées.

## Contrats et fichiers

- Export consommé : `schemas/normalized-metrics.schema.json`.
- Calcul : `python scripts/score-outliers.py --input <export.json> --output <scores.json> [--threshold <valeur-explicite>]`.
- Exemple : `fixtures/normalized-metrics.example.json`.

## Limites et délégation

- REFUSE tout accès réseau, scraping direct, navigation, API, OCR ou collecte de données ; délègue à `automation-scraping` puis consomme son export normalisé.
- REFUSE la modification de données sources ou de métriques brutes.
- REFUSE les conclusions de performance sans cohortes et période comparables.
- REFUSE les promesses de viralité, chiffres de preuve, témoignages ou résultats inventés.
- REFUSE la production des animations et vidéos finales ; délègue à `media-motion` avec un brief et une timeline documentés.
