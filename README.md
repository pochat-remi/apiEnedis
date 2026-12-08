# myEnedis

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz/docs/faq/custom_repositories/)

Intégration Home Assistant qui récupère les données de votre compteur Linky
(consommation, production, heures creuses/pleines, puissance max, Tempo,
EcoWatt) via la passerelle [MyElectricalData](https://www.v2.myelectricaldata.fr),
ou directement depuis les API Enedis pour les compteurs d'une entreprise.

> Ce dépôt est un fork de [saniho/apiEnedis](https://github.com/saniho/apiEnedis),
> qui n'est plus maintenu. Merci à saniho et aux contributeurs d'origine.
> La version 3 passe à l'API **MyElectricalData v2** : depuis l'arrêt des
> API Enedis v5 (octobre 2026, remplacées par *Data Connect 2026*),
> l'ancienne passerelle ne renvoie plus de mesures.

**Compatible avec la carte
[content-card-linky](https://github.com/saniho/content-card-linky).**

## Nouveautés de la version 3

- API MyElectricalData v2 (`www.v2.myelectricaldata.fr`), format Data Connect 2026.
- **Plusieurs PDL** : une entrée par compte MyElectricalData, avec les PDL de
  votre choix ; chaque PDL est un appareil « Linky » avec ses capteurs et ses
  propres réglages (prix HC/HP, heures creuses).
- **Plusieurs comptes** : ajoutez l'intégration une seconde fois avec la clé
  de l'autre compte MyElectricalData.
- Les noms des entités ne changent pas (`sensor.myenedis_<PDL>`, …) :
  historique et tableau de bord Énergie sont conservés.
- Compatible Home Assistant 2025.12 et suivants.
- **Accès direct Enedis** (3.2) : pour les compteurs dont votre entreprise est
  titulaire (compteurs professionnels que MyElectricalData ne peut pas suivre),
  avec une application de l'espace client entreprise Enedis.

## Prérequis

1. Créez un compte sur [www.v2.myelectricaldata.fr](https://www.v2.myelectricaldata.fr)
   et autorisez le partage des données de votre (vos) PDL avec Enedis.
2. Récupérez la **clé API** (le « secret client ») de votre compte
   MyElectricalData. Elle se saisit uniquement dans Home Assistant : ne la
   publiez pas (forum, ticket, capture d'écran).

## Mise à jour depuis une ancienne version (2.x ou dépôt saniho)

Depuis la version 3.1, l'intégration s'appelle `myenedis` (en minuscules) et
s'installe dans `custom_components/myenedis` : Home Assistant refuse désormais
les majuscules dans le nom (domaine) d'une intégration, et l'ancien
`myEnedis` ne peut plus être ajouté.

1. Installez cette version (voir ci-dessous).
2. Supprimez l'ancienne : dans HACS, `myEnedis sensor` → ⋮ → Supprimer, ou
   effacez le dossier `custom_components/apiEnedis`. **Ne supprimez pas
   l'entrée de l'intégration** dans Paramètres → Appareils et services :
   c'est elle qui est reprise.
3. Redémarrez Home Assistant, puis ajoutez l'intégration (Paramètres →
   Appareils et services → Ajouter une intégration → myEnedis). Elle
   détecte l'ancienne configuration : saisissez la clé API de votre compte
   MyElectricalData v2, gardez le PDL coché et validez les réglages (repris
   de l'ancienne version). Les capteurs (`sensor.myenedis_<PDL>`…), leurs
   noms et pièces, l'historique et le tableau de bord Énergie sont conservés.

Tant que l'ancienne version reste installée, l'ajout est refusé avec un
message qui l'indique.

## Installer l'intégration

<details>
  <summary><b>Via HACS (mise à jour en un clic) : </b></summary><br />

- Ouvrez HACS, cliquez sur `Intégration`, puis selectionnez le menu 3
  points en haut à droite.

\*si vous n'avez pas HACS, pour l'installer cela se passe ici :
[HACS : Ajoutez des modules et des cartes personnalisées](https://forum.hacf.fr/t/hacs-ajoutez-des-modules-et-des-cartes-personnalisees/359)

<br />
 <p align="center">
<img src="./img/HACS_add_repo_01.png" height="300"/>
 <br />
 </p>

- Ajoutez le dépôt personnalisé : `https://github.com/pochat-remi/apiEnedis`

<br />
 <p align="center">
<img src="./img/HACS_add_repo_02.png" width="600"/>
 <br />
 </p>

- Cliquez sur le bouton `Installer` de la carte correspondant à
  l'intégration

<br />
 <p align="center">
<img src="./img/HACS_install_integration_01.png" width="400"/>
 <br />
 </p>

- Cliquez sur le bouton `Installer` de la popup

<br />
 <p align="center">
<img src="./img/HACS_install_integration_02.png" width="600"/>
 <br />
 </p>

- La carte de l'intégration est maintenant rouge, signifiant qu'un
  redémarrage du serveur Home Assistant est nécessaire

<br />
 <p align="center">
<img src="./img/HACS_install_integration_03.png" width="400"/>
 <br />
 </p>

- Accédez à la vue `Contrôle du serveur` (`Configuration` ->
  `Contrôle du serveur`), puis cliquez sur le bouton `Redémarrer` dans la
  zone `Gestion du serveur`

<br />
 <p align="center">
<img src="./img/HACS_install_integration_04.png" width="400"/>
 <br />
 </p>

</details>

<details>
  <summary><b>Manuellement (à faire à chaque mise à jour)</b></summary>

- Dans votre propre dossier `custom_components`, créez un dossier nommé
  `myenedis` puis, copiez tout le contenu du dossier
  [myenedis](https://github.com/pochat-remi/apiEnedis/tree/main/custom_components/myenedis)
  dedans.

- Cliquez sur le bouton `Redémarrer` dans la zone `Gestion du serveur`

</details>

## Accès direct Enedis (compteurs professionnels)

Pour un compteur dont votre entreprise est titulaire, l'intégration peut
interroger Enedis directement, sans MyElectricalData :

1. Sur [mon-compte-entreprise.enedis.fr](https://mon-compte-entreprise.enedis.fr),
   menu *Vos données énergétiques* > *Vos API*, créez une application.
2. Ajoutez-lui les API suivantes (bouton *Ajouter une API*) :
   - `usagepointid_perimeter_synch` : liste de vos compteurs ;
   - `mesure_synchrone` (v3) : consommation, puissance max, courbe de charge ;
   - `customer_contract_summary` : date de mise en service ;
   - `situation_comptage` : plages heures creuses du compteur.
3. Pour un compteur en heures pleines / heures creuses, activez
   l'enregistrement de la courbe de charge : le partage HP/HC en dépend.
4. Dans Home Assistant, ajoutez l'intégration, choisissez *Accès direct
   Enedis*, puis saisissez l'**identifiant** (API Key / Consumer Key) et le
   **mot de passe** (API Secret / Consumer Secret) de l'application. Comme la
   clé MyElectricalData, ils ne se saisissent que dans Home Assistant.
   Si Enedis ne liste aucun compteur pour l'application, saisissez vos
   numéros de PRM (14 chiffres) : l'accès de l'application à chacun est
   vérifié.

Limites : Tempo et EcoWatt (données RTE, identiques pour tous) ne sont pas
fournis par cet accès, et l'API titulaire ne donne pas la puissance souscrite.

## Ajouter l'intégration

<details>
  <summary><b>Via l'interface graphique</b></summary>

- Accédez à la vue `Intégrations` (`Configuration` -> `Intégration`)

- Appuyez sur le bouton bleu `Ajouter l'intégration` en bas à droite de la
  vue

<br />
 <p align="center">
<img src="./img/HACS_add_integration_01.png" height="500"/>
 <br />
 </p>

- Tapez dans le champ de recherche qui vient d'apparaître : `myenedis` et
  cliquez sur l'intégration

<br />
 <p align="center">
<img src="./img/HACS_add_integration_02.png" height="300"/>
 <br />
 </p>

- Choisissez la source : *MyElectricalData* (particuliers) ou *Accès direct
  Enedis* (voir plus haut).
- Saisissez la **clé API** de votre compte MyElectricalData (ou
  l'identifiant et le mot de passe de l'application Enedis), puis
  `Soumettre` : la liste des PDL de ce compte s'affiche.
- Cochez les PDL à suivre (les PDL déjà suivis par une autre entrée
  n'apparaissent pas).
- Pour chaque PDL, renseignez :
  - le prix des heures creuses et celui des heures pleines (contrat HC/HP) ;
  - la case heures creuses si votre contrat en comporte ;
  - vos heures creuses si elles diffèrent de celles d'Enedis, par exemple
    `[['00:00','05:00'], ['22:00', '24:00']]` (vide = celles d'Enedis).

Pour changer de clé, ajouter ou retirer un PDL, ou modifier les réglages :
bouton **Configurer** de l'intégration.

- Validez la saisie avec le bouton `Soumettre`

<br />
 <p align="center">
<img src="./img/HACS_add_integration_03.png" width="300"/>
 <br />
 </p>

- Fermez la popup de confirmation en cliquant sur le bouton `Terminer`

*Si vous ne voyez pas l'intégration dans la liste, effacer le cache de
votre navigateur en faisant la combinaison de touche `CTRL+F5` ou
`CTRL+SHIFT+R`*

</details>
<details>
  <summary><b>En YAML << OBSOLETE >></b></summary>
</details>

### Redémarrer votre serveur Home Assistant

## Entité disponible

Pour chaque PDL, l'intégration crée un appareil `Linky <PDL>` et
l'entité `sensor.myenedis_<PDL>` ainsi que les capteurs associés
(veille, semaine, mois, HC/HP, Tempo, EcoWatt…). En accès direct Enedis,
il n'y a pas de capteurs Tempo ni EcoWatt.

<br />
 <p align="center">
<img src="./img/sensor_v2.png"/>
 <br />
 </p>

## "Ca ne marche pas"

### Forum HACF.FR

______________________________________________________________________

N'hésitez pas à aller faire un tour sur ce forum ou vous trouverez pleins
d'informations

https://forum.hacf.fr/t/hacs-ajoutez-des-modules-et-des-cartes-personnalisees/359

______________________________________________________________________


### Activer le débogue

<details>
  <summary><b>Via l'interface, temporairement : </b></summary><br />

Avec des traces de débogue il est généralement plus facile d'identifier
la cause d'un problème de fonctionnement.

Une manière c'est d'activer les messages de débogue dans le fichier
`config/home-assistant.log` en l'activant depuis l'interface.  Pour cela allez
directement vers [Outils de Développement > Services](https://my.home-assistant.io/redirect/developer_services/).

Puis, passer en mode `YAML` et copiez-collez le code suivant, puis cliquez
`APPELER LE SERVICE`:

```yaml
service: logger.set_level
data:
  custom_components.myenedis: debug

```

En image:

<p align="center"><img src="./img/ha_debug.png" width="300"/></p>

Le fichier `config/home-assistant.log` se remplit alors de pleins de traces
de débogue de l'intégration `myenedis`. Le bouton « Activer la journalisation
de débogage » de la page de l'intégration fonctionne aussi.


Ceci continue jusqu'au redémarrage de Home Assistant ou jusqu'à ce que vous
exécutez de la même manière que pour l'activation:


```yaml
service: logger.set_level
data:
  custom_components.myenedis: warning

```
</details>


## Historique des versions

**3.2.6** courbe de charge refusée : la carte affiche quand même la
consommation des 7 derniers jours (consommation journalière) ; sans heures
creuses, tout est compté en heures pleines, coût compris ; le refus n'est plus
affiché en erreur sur la carte (simple avertissement dans le journal)

**3.2.5** compteur sans production (ADAM-ERR0123) : production à 0 au lieu
d'une erreur qui relançait toute la mise à jour chaque heure

**3.2.4** courbe de charge facultative : quand Enedis la refuse faute de
quota (fréquent via MyElectricalData), la mise à jour continue (jour, semaine,
mois, année, puissance max) ; seule la répartition heures creuses / pleines
manque jusqu'à la mise à jour suivante

**3.2.3** accès direct Enedis : une erreur technique d'Enedis (500) est une
erreur d'appel, retentée une heure plus tard (elle passait pour une mise à jour
réussie sans valeur, retentée le lendemain) ; erreurs attribuées à Enedis, et
non à MyElectricalData

**3.2.2** mise en place d'une entrée sans attendre la première mise à jour
(elle se fait en arrière-plan) ; détail des erreurs Enedis dans le journal

**3.2.1** accès direct Enedis : saisie manuelle des PRM quand Enedis n'en
liste aucun, lecture plus tolérante de la liste et réponse décrite dans le
journal

**3.2.0** accès direct aux API Enedis avec une application de l'espace
client entreprise (compteurs professionnels) ; les plages heures creuses
du contrat sont appliquées quand aucune n'est saisie dans les réglages

**3.1.2** capteurs Tempo et EcoWatt sans erreur tant que leurs données
ne sont pas arrivées

**3.1.1** reprise de l'ancienne configuration lors de l'ajout de
l'intégration (elle n'était pas déclenchée au redémarrage)

**3.1.0** domaine `myenedis` en minuscules (exigé par Home Assistant),
reprise des entrées et capteurs de l'ancien domaine `myEnedis`

**3.0.0** API MyElectricalData v2 (Data Connect 2026), plusieurs PDL et plusieurs comptes, compatibilité Home Assistant 2025.12+

Cette partie n'est pas tenu à jour.

<details>
  <summary><b>VERSION</b></summary>

**2.2.0** activation de myElectricData & du production sensor

**2.0.3.0** preparation pour myElectricData & corrections mineures

**ajout de la possibilité d'utiliser myElectricData d'ici peu**

Attention le service enedisGateway sera desactivé en mai 2023, mais myElectricData prendra la releve.

Pensez à vous enregistrer sur https://www.myelectricaldata.fr/

ps : le token myelectridata n'est pas compatible avec celui de enedsgateway ...

**1.2.0.0** refactoring du code

**suppression de la configuration possible par le fichier yaml, uniquement
possible via l'integration**

heures creuses disponible dans l'interface de l'integration

**1.1.2.2** possibilité de forcer ses propres horaires dans le yaml(
differentes de celles de enedis)

tag heures_creuses

Possibilité de forcer l'absence de HC/HP, meme si Enedis en fournit

tag heuresCreusesON

dans l'integration yaml et via flow, possibilité de forcer l'absence de
HC/HP

`heuresCreusesON: False`

**1.1.0.0**

nouvelle version, permettant l'integration via flow

**1.0.4.0**

gestion de contrat recent, correction calcul de monté si relevé compteur
par tranche de 10 minutes, 30 minutes

attention le nom du sensor contiendra maintenant le numéro de PDL( cela
permet de piloter plusieurs compteurs )

**1.0.2.5**

state general du sensor converti en Kwh

correction de bugs

**1.0.2.4**

add Unit of measurement

**1.0.2.3**

correction bug

**1.0.2.2**

ajout de la gestion des heures HC/HP, pour cela indiquer dans votre sensor
yalm les tranches horaires

ajout gestion du calcul du prix sur la veille

**changement du nom du sensor dans le sensor.yaml, myEnedis remplace
apiEnedis**

**1.0.2.0**

integration à HACS

**changement du nom du sensor dans le sensor.yaml, myEnedis remplace
apiEnedis** **1.0.1.2**

Delay est maintenant facultatif dans sensor.yaml

ajout de la consmmation last week, and current week

**1.0.1.1**

gestion des contrats de moins de 2 ans

remonté d'un statut indiquant l'erreur remonté par la gateway s'il y a
erreur

**1.0.1.0**

ajout de la remontée yesterday au niveau du state pour permettre
l'utilisation par certaines card( graphique par exemple )

**1.0.0.0**

premiere version

</details>
