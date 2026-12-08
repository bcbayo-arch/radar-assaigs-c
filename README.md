# Radar d'assaigs clínics · mesotelioma pleural

Cerca setmanal d'assaigs clínics de mesotelioma pleural a Catalunya, la resta d'Espanya i Europa.
Consulta tres registres oficials, fusiona els duplicats, fa llegir els criteris d'inclusió a una IA
local (Ollama) i compara el resultat amb un perfil clínic anònim que no surt mai de l'ordinador.

Cada setmana genera:

- **Un correu privat** amb les novetats, els canvis d'estat i els avisos personalitzats.
- **Un dashboard públic** a GitHub Pages (`docs/`) amb els assaigs, sense cap dada del perfil.

> Eina d'ajuda per preparar la conversa amb l'oncòleg. No és consell mèdic: l'elegibilitat real la
> decideix l'equip de cada assaig.

## Privadesa

Aquestes regles no tenen excepcions:

- Els informes originals (`medical-reports/`), el perfil (`config/patient_profile.yaml`), el `.env`,
  la base de dades (`state/`) i la carpeta `private/` estan a `.gitignore`. No es versionen mai.
- Cap nom, cognom, DNI, CIP, NHC, metge ni hospital del pacient pot entrar al codi, als prompts ni al
  repositori. El perfil només conté dades clíniques anònimes.
- La IA no veu mai el perfil: només llegeix el text públic de cada assaig. La comparació amb el
  perfil la fa codi determinista (`radar/scoring.py`) i el resultat personal només va al correu.
- Abans de cada publicació, `radar/privacy.py` revisa els fitxers que es pujaran (llista de termes
  prohibits a `private/denylist.txt` i patrons de CIP i DNI) i atura la publicació si en troba cap.
  `python -m radar instal-hook` afegeix la mateixa revisió com a *pre-commit* de Git.

## Fonts

| Font | Accés | Notes |
|---|---|---|
| ClinicalTrials.gov | API v2 oficial | Cerca per malaltia i per dianes (BAP1, mesotelina, MTAP, NF2/TEAD, CDKN2A) amb centres a Europa |
| REEC (AEMPS) | API pública del registre | Estat i centres per comunitat autònoma |
| CTIS (EMA) | API pública del portal | Estat per país i centres; cal per als assaigs de la UE posteriors al 2023 |

Si una font falla, el radar continua amb les altres, reutilitza les dades de l'última execució
correcta d'aquella font i ho avisa al correu.

## Com decideix què mostrar

1. **Rellevància**: específic de mesotelioma, *basket* de tumors sòlids que inclou mesotelioma, o
   fàrmac contra una diana rellevant. Els estudis només de mesotelioma peritoneal queden fora.
2. **Distància**: nivell 1 Catalunya, 2 resta d'Espanya, 3 Europa (UE, Regne Unit, Suïssa, Noruega).
   Els assaigs sense cap centre europeu es descarten.
3. **Estat**: reclutant o a punt de reclutar. Els actius que ja no recluten s'hi poden afegir.
4. **Prioritat**: una puntuació de 0 a 100 a partir de la rellevància, l'estat, la distància i els
   criteris llegits per la IA (context de línia de tractament, biomarcadors, antecedents, funció renal…).

Un assaig **no es descarta mai** per exigir un biomarcador que encara no s'ha testat ni per excloure
neoplàsies prèvies: es marca perquè es revisi amb l'oncòleg.

La IA només s'executa per als assaigs nous o modificats. La resta reutilitza l'avaluació desada a
`state/radar.sqlite`. Si Ollama no respon, s'usa una lectura heurística i el correu ho indica.

## Instal·lació

Cal Python 3.10 o posterior, [Ollama](https://ollama.com) i Git.

### macOS (ordinador principal)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
ollama pull qwen3:32b
cp config/patient_profile.example.yaml config/patient_profile.yaml   # i ompliu-lo
cp .env.example .env                                                  # i ompliu-lo
```

### Windows (sense GPU)

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
ollama pull qwen3:4b-instruct
copy config\patient_profile.example.yaml config\patient_profile.yaml
copy .env.example .env
```

Al `.env` d'aquest ordinador poseu `RADAR_IA_MODEL=qwen3:4b-instruct`: amb 8 GB de RAM i sense GPU,
el model gran no hi cap. Les avaluacions són més pobres que amb `qwen3:32b`.

### Correu (Gmail)

1. Activeu la verificació en dos passos al compte de Gmail que enviarà el correu.
2. Creeu una contrasenya d'aplicació a <https://myaccount.google.com/apppasswords>.
3. Poseu-la a `RADAR_SMTP_PASSWORD` del `.env`, amb el compte a `RADAR_SMTP_USER` i
   `RADAR_MAIL_FROM`, i els destinataris a `RADAR_MAIL_TO` (separats per comes).
4. Comproveu-ho amb `python -m radar correu-prova`.

## Ús

```bash
.venv/bin/python -m radar executar                 # execució completa amb la configuració
.venv/bin/python -m radar executar --sense-ia      # només heurística, per provar ràpid
.venv/bin/python -m radar executar --correu file   # desa el correu a state/outbox/ sense enviar-lo
.venv/bin/python -m radar executar --sense-push    # no publica a GitHub
.venv/bin/python -m radar estat                    # últimes execucions
.venv/bin/python -m radar privacitat docs/         # revisa fitxers abans de pujar-los
.venv/bin/python -m unittest discover tests        # tests (sense xarxa ni IA)
```

Per veure el dashboard en local:

```bash
python3 -m http.server 8765 --directory docs
```

La primera execució amb `qwen3:32b` tarda entre una i dues hores (uns 80 segons per assaig). Les
setmanes següents només s'avaluen els assaigs nous o modificats.

## Programació setmanal

| Sistema | Instal·lar | Quan |
|---|---|---|
| macOS | `scripts/macos/install-launchd.sh` | Dilluns 07:30; si el Mac dormia, en despertar-se |
| Windows | `powershell -ExecutionPolicy Bypass -File scripts\windows\instal-tasca.ps1` | Dilluns 08:00; si estava apagat, en encendre'l |

Tots dos scripts engeguen Ollama si cal, eviten que l'ordinador s'adormi durant l'execució i deixen
el registre a `state/logs/setmanal-AAAA-MM-DD.log`. Per desinstal·lar: `install-launchd.sh
--desinstal-la` o `instal-tasca.ps1 -Desinstalla`.

A macOS el projecte ha de ser fora de `~/Documents`, `~/Desktop` i `~/Downloads`: són carpetes
protegides i launchd no hi pot entrar (`Operation not permitted`). Per això viu a `~/radar-assaigs-c`.
L'instal·lador s'atura si detecta una d'aquestes carpetes.

## Ordinador de reserva

Només un ordinador ha de tenir la tasca setmanal activa; si no, arriben dos correus i els dos
publiquen. Abans de cada execució que publica, el radar fa `git pull --ff-only`, així que es pot
canviar d'ordinador sense conflictes.

Els fitxers privats no són a GitHub: copieu-los a mà (USB, no pel núvol) al segon ordinador:
`config/patient_profile.yaml`, `.env`, `private/denylist.txt` i, per conservar l'historial,
`state/radar.sqlite`. No poseu el projecte dins d'una carpeta sincronitzada (OneDrive, iCloud).

## Publicació a GitHub Pages

1. Creeu un repositori a GitHub i afegiu-lo com a `origin`.
2. A *Settings › Pages*, publiqueu la branca `main`, carpeta `/docs`.
3. A `config/settings.yaml`, poseu `publicacio.git_push: true`.
4. Poseu l'adreça del dashboard a `RADAR_DASHBOARD_URL` del `.env`.

El radar només fa *commit* de `docs/data/trials.json` i `docs/data/metadata.json`, després de passar
la revisió de privadesa.

## Estructura

```
config/          settings.yaml (públic) · patient_profile.yaml (privat) · exemple de perfil
radar/           codi: fonts, fusió, rellevància, IA, puntuació, exportació, correu, publicació
docs/            dashboard estàtic (GitHub Pages) i dades públiques a docs/data/
scripts/         programació setmanal per a macOS i Windows
tests/           tests unitaris
state/           base de dades, registres i correus desats (privat)
private/         auditoria clínica i llista de termes prohibits (privat)
```
