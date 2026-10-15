# Plan visuel – jeu PS1 moderne (Unity URP)

Oct 10, 2026 · @Zacharie

## Contexte et contraintes

Objectif : un jeu PS1 (low poly, textures pixelisées) qui se distingue par des techniques de rendu peu coûteuses, récentes ou oubliées.

- **Moteur :** Unity, URP (Forward+ conseillé). Machine de dev : MacBook M1 (Metal).
- **Ambiance :** exploration / contemplatif, rêve / surréaliste, avec de l'action.
- **Décors :** extérieurs ouverts et intérieurs / couloirs. Géométrie statique mais très grande.
- **Fidélité PS1 :** libre, le low poly est un point de départ.
- **Résolution :** rendu en haute résolution, pas de rendu interne basse résolution. Seules les textures sont pixelisées.
- **Cycle jour/nuit :** requis.
- **Cible matérielle :** doit tourner sur n'importe quel ordinateur.
- **Refusé :** GI bakée dans les couleurs de vertex (trop « vieux » visuellement).

## Plan retenu

Quatre briques, toutes compatibles avec « n'importe quel ordinateur ». La pièce centrale est l'éclairage par texel, appliqué aussi à la GI.

| Brique | Solution choisie | Coût | Pourquoi |
| --- | --- | --- | --- |
| Éclairage par texel | Shader maison (Shader Graph + Custom Function) | Gratuit | Ombres et lumière alignées sur la grille des texels : cohérent avec les textures en haute résolution |
| Volumétrie (soleil seul) | [Unity-URP-Volumetric-Light](https://github.com/CristianQiu/Unity-URP-Volumetric-Light) (CristianQiu) | Gratuit, open source | Intégré aux Volumes URP, Unity 6 render graph, modifiable |
| Ciel physique | [PBSky pour URP](https://discussions.unity.com/t/open-source-physically-based-sky-for-urp/1610859) | Gratuit, open source | Ciel, diffusion, brouillard en hauteur, ambiance dynamique pour le jour/nuit |
| Illumination globale | Adaptive Probe Volumes + Lighting Scenarios (natif Unity 6) | Gratuit, quasi nul à l'exécution | Géométrie statique + jour/nuit par mélange de bakes |

### 1. Éclairage par texel

- Principe : arrondir l'UV au centre du texel, reconstruire la position monde avec les dérivées écran, puis échantillonner ombres et lumière à cette position.
- Base de code publique : fil du forum Unity « The Quest for Efficient Per-Texel Lighting » (GreatestBear).
- Le même aimantage sert à échantillonner les sondes APV : la GI devient pixelisée elle aussi. C'est le point qui rend le look unique.
- Alternatives : Retro Master d'Andicraft (gratuit, URP 2020/2021, à adapter à Unity 6, souci connu avec les normal maps) ; Retro Shaders Pro de Daniel Ilett (payant, maintenu) ; 3D Pixel Art Shadows (8,99 $, dernière version janvier 2022).

### 2. Brouillard volumétrique raymarché

- Uniquement le soleil, donc le principal défaut du plugin (coût des lumières multiples) ne s'applique pas.
- Limites : objets transparents mal mélangés avec le brouillard ; brouillard limité à une distance maximale.
- En haute résolution, le coût dépend du nombre de pas par pixel : le garder bas et compenser par du bruit. Option : calculer seulement le brouillard à demi-résolution.
- Stylisation possible : quantifier les couleurs du brouillard ou le dither.
- Écarté : le brouillard de Mirza Beig, léger mais en version Lite (fonctions avancées réservées à une future version Pro).

### 3. Ciel physique (PBSky)

- Portage du ciel physique de HDRP 17, basé sur l'approche de Hillaire (2020), qui passe du mobile au PC.
- Installation : renderer feature Physically Based Sky URP, puis overrides Visual Environment, Physically Based Sky et Fog dans le Volume.
- À surveiller : bug signalé où, soleil près de l'horizon, l'horizon s'affiche par-dessus des objets occultants.
- Idée onirique : pousser les paramètres hors du réel (ciel violet, atmosphère type Mars).
- Alternative : [AtmosphereScattering](https://jojo-lyu.notion.site/Atmosphere-0216c5732f3a40b78fa9847e79ba342d) de LvJunYu, pensé pour mobile.

### 4. Illumination globale (APV + Lighting Scenarios)

1. Baker la GI une fois par moment clé : aube, midi, coucher de soleil, nuit (+ 1 ou 2 si les transitions manquent de nuances).
2. Pour les bakes suivants, régler Probe Positions sur Don't Recalculate : seule la lumière indirecte est recalculée.
3. À l'exécution, mettre à jour le facteur de mélange chaque frame via l'API ProbeReferenceVolume.
4. Soleil direct et ombres restent en temps réel ; les sondes apportent le rebond.

Limites : sondes grossières (fuites à travers les murs fins : murs plus épais ou densité accrue en intérieur) ; bake long et lourd sur un très grand monde (découper en scènes et Baking Sets) ; le mélange entre deux bakes est une interpolation, pas physiquement exacte.

## Pistes en réserve

Ces techniques restent compatibles avec le plan et peuvent s'ajouter plus tard.

| Technique | Usage dans le jeu | Coût | Remarque |
| --- | --- | --- | --- |
| Six-way lighting (VFX Graph, sortie Six-Way Smoke Lit) | Fumée, nuages, poussière, brume de rêve qui réagissent à la lumière | Faible | Supporté en URP ; 6 lightmaps dans 2 textures RGBA, bake dans Blender ou EmberGen ; bake basse résolution, filtrage point |
| Dithering stable sur les surfaces (Rune Skovbo Johansen) | Ombres, brume, transitions oniriques | Faible | Points collés aux surfaces, taille constante à l'écran ; licence MPL (seules les modifs du shader à partager) |
| Vertex Animation Textures (OpenVAT) | Tissu, fluide, destruction, métamorphoses | Négligeable | Simulation Blender rejouée via texture ; baker à 8–12 i/s sans interpolation pour un mouvement saccadé |
| Déformation par vertex shader | Tremblement PS1 modulé, monde qui ondule en rêve, végétation au vent, objets gélatineux | Quasi nul | Quelques nœuds Shader Graph |
| Eau Gerstner | Surfaces d'eau | Faible | Maillage grossier, mousse par profondeur, réflexion planaire ou géométrie miroir |
| Interior mapping | Fenêtres montrant des pièces impossibles | Très faible | Une cubemap suffit ; implémentation libre Gaxil/Unity-InteriorMapping |
| Portails par stencil | Pièces plus grandes dedans que dehors, couloirs non euclidiens | Très faible | Colle à l'ambiance onirique |
| Cartes de lumière et sprites additifs | Faux rayons, halos, lucioles | Très faible | Souvent plus joli que du vrai volumétrique dans ce style |
| Palette globale par LUT | Unifier les effets modernes, palette par zone | Faible | Quantification 16–64 couleurs + dithering ; à doser en haute résolution |
| Texel Splatting (Dylan Ebert, mars 2026) | Niveau ou séquence onirique signature | Expérimental | Scène rendue dans une cubemap depuis un point fixe ; pensé pour le pixel art, à réévaluer vu le choix de la haute résolution |

## Pistes écartées

| Piste | Raison |
| --- | --- |
| Rendu interne en basse résolution (style t3ssel8r) | Choix esthétique : le jeu reste en haute résolution |
| GI dans les couleurs de vertex | Rendu jugé trop vieux |
| Radiance Cascades comme GI principale | La version jouable est en espace écran (ne voit pas hors champ) ; la 3D monde reste de la recherche ; coûteux en haute résolution. Gardé comme couche optionnelle future (lumières dynamiques de nuit) |
| Brouillard de Mirza Beig | Version Lite limitée ; CristianQiu préféré |

## Prochaines étapes

- [ ] Écrire le shader d'éclairage par texel (Shader Graph + Custom Function)
- [ ] Installer PBSky et brancher le soleil sur le cycle jour/nuit
- [ ] Installer le brouillard volumétrique de CristianQiu, régler le nombre de pas
- [ ] Activer APV + Lighting Scenarios, baker aube / midi / coucher / nuit, script de mélange
- [ ] Échantillonner l'APV à la position aimantée au texel
- [ ] Tester sur le M1 en haute résolution

## Sources

- [The Quest for Efficient Per-Texel Lighting – Unity Discussions](https://discussions.unity.com/t/the-quest-for-efficient-per-texel-lighting/700574)
- [Retro Master Shader – Andicraft](https://andicraft.itch.io/retro-master-shader)
- [Retro Shaders Pro 1.4 – Daniel Ilett](https://danielilett.itch.io/psx-shaders-pro-for-unity-urp/devlog/998452/version-14-brings-hull-outlines-and-texel-aligned-shading)
- [3D Pixel Art Shadows – Asset Store](https://assetstore.unity.com/packages/vfx/shaders/3d-pixel-art-shadows-texel-space-lighting-shader-for-urp-170074)
- [Unity URP Volumetric Light – CristianQiu](https://github.com/CristianQiu/Unity-URP-Volumetric-Light)
- [Volumetric Fog – Mirza Beig (80.lv)](https://80.lv/articles/grab-mirza-beig-s-free-volumetric-fog-asset-for-unity-urp/)
- [Physically Based Sky for URP – Unity Discussions](https://discussions.unity.com/t/open-source-physically-based-sky-for-urp/1610859)
- [AtmosphereScattering – LvJunYu](https://jojo-lyu.notion.site/Atmosphere-0216c5732f3a40b78fa9847e79ba342d)
- [Hillaire – Scalable Sky and Atmosphere (2020)](https://diglib.eg.org/items/8a3e5350-18b3-46bd-9274-3add5af88c75/full)
- [APV Lighting Scenarios – Unity docs](https://docs.unity3d.com/Manual/urp/probevolumes-bakedifferentlightingsetups)
- [Adaptive Probe Volumes – Unity docs](https://docs.unity3d.com/Manual/urp/probevolumes-concept.html)
- [Six-way lighting – Unity docs](https://docs.unity3d.com/Packages/com.unity.visualeffectgraph@17.6/manual/six-way-lighting.html)
- [Surface-Stable Fractal Dithering – runevision](https://runevision.com/tech/dither3d)
- [OpenVAT – Unity Discussions](https://discussions.unity.com/t/vertex-animation-textures-an-elegant-solution-for-baked-simulations-and-advanced-deforming-animation-openvat/1680369)
- [Unity-InteriorMapping – Gaxil](https://github.com/Gaxil/Unity-InteriorMapping)
- [Texel Splatting – arXiv](https://arxiv.org/abs/2603.14587)
- [Holographic Radiance Cascades – arXiv](https://arxiv.org/pdf/2505.02041)
