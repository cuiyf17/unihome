"""Settings labels dictionary shard A."""
from __future__ import annotations

_LABELS_A = {
    'de': """\
xiaomihub lokaler Hub
Automatisch: an, wenn gefunden
Xiaomi-Zentralhub
Automatisch: an, wenn gefunden
Gerootete Gateways
Automatisch: an, wenn gefunden
xiaomihub-Host
Leer = automatisch suchen
xiaomihub-MQTT-Port
0 = Standard
Aqara-Hubs
Automatisch: an, wenn ein Hub gefunden oder eingetragen wurde
Aqara-Hub-Adressen
Zusätzliche Hubs neben den gefundenen, durch Komma getrennt
Aqara-LAN-Schlüssel
Das LAN-Protokoll-Passwort aus der App; leer = nur lesen
miio über LAN
Cloud-Push
Cloud-Anfragen (Ersatzweg)
Abfrageintervall (s)
Nur Geräte ohne Push; 0 = aus
Nur abfragen, wenn kein lokaler Pfad besteht
Lokal erreichbare Geräte nicht mehr zeitgesteuert abfragen; nur reine Cloud-Geräte ohne Push abfragen
Cloud-Region
Bluetooth dieses Hosts verwenden
Mit dem Bluetooth-Adapter des Home-Assistant-Hosts scannen
Anfrage-Timeout (s)
Längste Wartezeit auf einem Pfad, bevor der nächste drankommt
Von Push-Pfaden lesen
Ein Pfad, der gerade gepusht hat, kennt den aktuellen Zustand; Lesen verursacht keinen Gerätedatenverkehr
Langsame Lesezugriffe absichern
Ist der erste Pfad langsamer als üblich, wird zusätzlich der nächste gefragt; die erste Antwort gewinnt
Absicherung auch über die Cloud
Verbraucht Cloud-Anfragekontingent
Fehler, bevor ein Pfad pausiert
Während der Pause werden sofort andere Pfade genutzt
Pfadpause (s)
Danach eine Testanfrage; bei Erfolg läuft der Pfad wieder
Nicht standardkonforme Entitäten ausblenden
Herstellerspezifische Eigenschaften starten deaktiviert; bei Bedarf in HA aktivieren
Log-Stufe
KI-Steuerung einschalten
KI-Anfragen senden Namen und Zustände der für die KI erlaubten Geräte an den eingestellten KI-Dienst.
Adresse des KI-Dienstes
OpenAI-kompatible API; leer = nur auf diesem Computer suchen (127.0.0.1:8092, :11434, :1234)
Schlüssel des KI-Dienstes
Optional; für einen lokalen Dienst ohne Schlüssel leer lassen
KI-Modell
Aus der Modellliste des Dienstes wählen; leer = das erste
KI-Aktionen ausführen lassen
Aus = KI, Regeln und der Verwalter steuern nichts
KI-Verwalter
Die KI sucht gelegentlich sichere Aktionen an den erlaubten Geräten und führt sie aus; alles wird protokolliert
Intervall des KI-Verwalters (s)
Mindestens 300 s
Lokale Hubs
Verbindungspfade
Xiaomi-Cloud
Bluetooth
Routing
Entitäten
Allgemein
KI-Steuerung
Automatisch
An
Aus
ZhongHong Klima-Gateway
ZhongHong-Gateway verwenden
Aktiv, sobald eine Adresse gesetzt ist; das LAN wird nie gescannt
Verbindungsart
UDP 43708 (<1 ms) bei B17 und lokalen Firmwares verwenden
Gateway-Adresse
Gateway-IP eintragen; leer = aus
Gateway-Port
0 = Protokollstandard (UDP 43708 / TCP 9999)
Gateway-Nummer
Gateway-Adresse (0 bei B17; bei UDP automatisch erkannt)
UDP direkt (43708, empfohlen)
TCP dauerhaft (9999)
Panel-Navigation
Tab „Energie“ ausblenden
Energie-Tab ausblenden, wenn nicht benötigt (ohne Konfiguration kein Hintergrundaufwand)
Tab „Ökosysteme“ ausblenden
Multi-Ökosystem-Tab für eine reine Mi-Home-Ansicht ausblenden
Tab „Migration“ ausblenden
Migrationsassistent-Tab nach dem Wechsel ausblenden
Tab „KI“ ausblenden
KI-Steuerungs-Tab ausblenden, wenn nicht genutzt
KI-Protokoll
auto erkennt OpenAI, Anthropic oder Ollama anhand der Adresse
Sampling-Temperatur
Steuert die Zufälligkeit (0 bis 2; 0 für stabile Antworten)
Maximale Ausgabe-Tokens
0 = unbegrenzt; maximal 32768
Gesprächsverlauf (Runden)
Gespeicherte Runden für Assist (0 = aus, maximal 20)
Emojis aus Antworten entfernen
Entfernt Emojis vor der Rückgabe oder Sprachausgabe
Flex-Modus bei Schaltern automatisch aktivieren
Aktiviert den Flex-Schaltermodus automatisch für alle unterstützten Aktoren und Wandschalter, einschließlich neuer Geräte
Nächsten Raum für neue BLE-/Mesh-Geräte automatisch zuweisen
Weist nicht zugeordneten neuen Bluetooth- und Mesh-Geräten automatisch den nächsten Xiaomi-Konto- und Home-Assistant-Raum anhand von Proxy-, Gateway- und Nachbargerätesignalen zu
Neue BLE-/Mesh-Geräte automatisch erkennen und hinzufügen
Synchronisiert bei neuen Bluetooth- oder Mesh-Signalen automatisch neu gekoppelte Xiaomi-Geräte samt Schlüsseln, bindet unverschlüsselte Sensoren direkt ein und registriert sie im System
Zurückgesetzte BLE-Mesh-Schalter automatisch wiederherstellen
Erkennt versehentlich per Schaltfolge zurückgesetzte bekannte BLE-Mesh-Schalter, bindet sie über das nächste Xiaomi-Gateway neu ein und stellt Name, Raum und Flex-Modus wieder her.""",
    'es': """\
Hub local xiaomihub
Automático: activado si se encuentra
Concentrador central Xiaomi
Automático: activado si se encuentra
Pasarelas con root
Automático: activado si se encuentra
Host de xiaomihub
Vacío = buscarlo automáticamente
Puerto MQTT de xiaomihub
0 = predeterminado
Hubs Aqara
Automático: activado si se encuentra o se introduce un hub
Direcciones de hubs Aqara
Hubs que añadir además de los encontrados, separados por comas
Clave LAN de Aqara
La contraseña del protocolo LAN que figura en la app; vacío = solo lectura
miio por LAN
Notificaciones de la nube
Peticiones a la nube (respaldo)
Intervalo de sondeo (s)
Solo dispositivos sin notificaciones; 0 = desactivado
Sondear solo si no hay ruta local
No sondear periódicamente los dispositivos alcanzables en local; sondear solo los de nube sin notificaciones
Región de la nube
Usar el Bluetooth de este host
Escanear con el adaptador Bluetooth del host de Home Assistant
Tiempo de espera por petición (s)
Espera máxima en una ruta antes de pasar a la siguiente
Leer de las rutas con notificaciones
Una ruta que acaba de notificar tiene el estado actual; leerla no genera tráfico hacia el dispositivo
Cubrir lecturas lentas
Si la primera ruta va más lenta de lo habitual, se consulta también la siguiente; gana la primera respuesta
Cubrir también con la nube
Consume cuota de peticiones a la nube
Fallos antes de pausar una ruta
Durante la pausa se usan otras rutas de inmediato
Pausa de la ruta (s)
Después se hace una petición de prueba; si funciona, la ruta se reanuda
Ocultar entidades no estándar
Las propiedades propias del fabricante empiezan desactivadas; actívalas en HA si hace falta
Nivel de registro
Activar el control por IA
Las solicitudes de IA envían los nombres y estados de los dispositivos permitidos al servicio de IA configurado.
Dirección del servicio de IA
API compatible con OpenAI; vacío = buscar solo en este equipo (127.0.0.1:8092, :11434, :1234)
Clave del servicio de IA
Opcional; déjala vacía para un servicio local sin clave
Modelo de IA
Elige de la lista de modelos del servicio; vacío = el primero
Permitir que la IA ejecute acciones
Desactivado = la IA, las reglas y el asistente no controlan nada
Asistente de IA
De vez en cuando la IA busca acciones seguras en los dispositivos permitidos y las ejecuta; todo queda registrado
Intervalo del asistente de IA (s)
Mínimo 300 s
Concentradores locales
Rutas de conexión
Nube de Xiaomi
Bluetooth
Enrutamiento
Entidades
General
Control por IA
Automático
Activado
Desactivado
Pasarela de aire ZhongHong
Usar la pasarela ZhongHong
Se activa al indicar una direccion; nunca se escanea la red local
Transporte
Usa UDP 43708 (<1 ms) en B17 y firmwares locales
Direccion de la pasarela
Escribe la IP de la pasarela; vacio = desactivado
Puerto de la pasarela
0 = predeterminado del protocolo (UDP 43708 / TCP 9999)
Numero de pasarela
Direccion de la pasarela (0 en B17; autodetectada en UDP)
UDP directo (43708, recomendado)
TCP persistente (9999)
Navegación del panel
Ocultar pestaña Energía
Ocultar la pestaña Energía cuando no se use (cero consumo en segundo plano si no está configurada)
Ocultar pestaña Ecosistemas
Ocultar la pestaña multi-ecosistema para una vista solo de Mi Home
Ocultar pestaña Migrar
Ocultar la pestaña del asistente de migración al terminar
Ocultar pestaña IA
Ocultar la pestaña de control IA cuando no se use
Protocolo de IA
auto elige OpenAI, Anthropic u Ollama según la dirección
Temperatura de muestreo
Controla la aleatoriedad (0 a 2; 0 para respuestas estables)
Máximo de tokens de salida
0 = sin límite; hasta 32768
Turnos de memoria
Turnos recientes guardados en Assist (0 = desactivado, máx. 20)
Quitar emojis de las respuestas
Elimina símbolos emoji antes de responder o hablar
Activar modo flex automático en interruptores
Activa automáticamente el modo flex en todos los interruptores y módulos compatibles, incluidos los dispositivos nuevos
Asignar habitación más cercana a nuevos dispositivos BLE/Mesh
Asigna automáticamente dispositivos Bluetooth y Mesh nuevos sin habitación a la habitación más cercana de la cuenta Xiaomi y Home Assistant según la señal del proxy, puerta de enlace y dispositivos cercanos
Descubrir y añadir automáticamente nuevos dispositivos BLE/Mesh
Al detectar nuevos anuncios Bluetooth o Mesh cercanos, sincroniza automáticamente los dispositivos y claves recién emparejados en la cuenta Xiaomi, integra sensores sin cifrar y los registra en el hogar
Autocuración de interruptores BLE Mesh restablecidos
Detecta interruptores y relés BLE Mesh conocidos restablecidos por pulsación continua, los revincula mediante la puerta de enlace Xiaomi más cercana y restaura nombre, habitación y modo flex.""",
    'fr': """\
Hub local xiaomihub
Automatique : actif si trouvé
Hub central Xiaomi
Automatique : actif si trouvé
Passerelles rootées
Automatique : actif si trouvé
Hôte xiaomihub
Vide = recherche automatique
Port MQTT de xiaomihub
0 = par défaut
Hubs Aqara
Automatique : actif si un hub est trouvé ou saisi
Adresses des hubs Aqara
Hubs à ajouter en plus de ceux trouvés, séparés par des virgules
Clé LAN Aqara
Le mot de passe du protocole LAN indiqué dans l'app ; vide = lecture seule
miio en LAN
Push du cloud
Requêtes au cloud (secours)
Intervalle d'interrogation (s)
Uniquement les appareils sans push ; 0 = désactivé
Interroger seulement sans chemin local
Ne plus interroger périodiquement les appareils joignables en local ; interroger seulement ceux du cloud sans push
Région du cloud
Utiliser le Bluetooth de cet hôte
Scanner avec l'adaptateur Bluetooth de l'hôte Home Assistant
Délai d'attente par requête (s)
Attente maximale sur un chemin avant de passer au suivant
Lire depuis les chemins qui envoient du push
Un chemin qui vient d'envoyer un état a des données à jour ; le lire ne génère aucun trafic vers l'appareil
Doubler les lectures lentes
Si le premier chemin est plus lent que d'habitude, interroger aussi le suivant ; la première réponse l'emporte
Doubler aussi vers le cloud
Consomme le quota de requêtes du cloud
Échecs avant la pause d'un chemin
Pendant la pause, les autres chemins sont utilisés aussitôt
Pause du chemin (s)
Ensuite une requête d'essai ; si elle réussit, le chemin reprend
Masquer les entités non standard
Les propriétés propres au fabricant sont désactivées au départ ; activez-les dans HA si besoin
Niveau de journal
Activer le contrôle par IA
Les requêtes IA envoient les noms et états des appareils autorisés au service d'IA configuré.
Adresse du service d'IA
API compatible OpenAI ; vide = chercher uniquement sur cet ordinateur (127.0.0.1:8092, :11434, :1234)
Clé du service d'IA
Facultatif ; laissez vide pour un service local sans clé
Modèle d'IA
À choisir dans la liste des modèles du service ; vide = le premier
Laisser l'IA exécuter des actions
Désactivé = l'IA, les règles et l'intendant ne contrôlent rien
Intendant IA
De temps en temps, l'IA cherche des actions sûres sur les appareils autorisés et les exécute ; tout est journalisé
Intervalle de l'intendant IA (s)
Au moins 300 s
Hubs locaux
Chemins de connexion
Cloud Xiaomi
Bluetooth
Routage
Entités
Général
Contrôle par IA
Automatique
Activé
Désactivé
Passerelle clim ZhongHong
Utiliser la passerelle ZhongHong
Actif des qu'une adresse est indiquee ; le reseau local n'est jamais scanne
Mode de liaison
Utiliser UDP 43708 (<1 ms) sur B17 et firmwares locaux
Adresse de la passerelle
Saisir l'IP de la passerelle ; vide = desactive
Port de la passerelle
0 = valeur par defaut du protocole (UDP 43708 / TCP 9999)
Numero de passerelle
Adresse de la passerelle (0 sur B17 ; detectee auto en UDP)
UDP direct (43708, recommande)
TCP persistant (9999)
Navigation du panneau
Masquer l'onglet Énergie
Masquer l'onglet Énergie s'il n'est pas utilisé (zéro charge en arrière-plan sans configuration)
Masquer l'onglet Écosystèmes
Masquer l'onglet multi-écosystèmes pour une vue purement Mi Home
Masquer l'onglet Migration
Masquer l'onglet d'assistant de migration une fois terminé
Masquer l'onglet IA
Masquer l'onglet de contrôle IA s'il n'est pas utilisé
Protocole IA
auto choisit OpenAI, Anthropic ou Ollama selon l'adresse
Température d'échantillonnage
Contrôle la variabilité (0 à 2 ; 0 pour des réponses stables)
Jetons de sortie max.
0 = illimité ; jusqu'à 32768
Tours d'historique
Tours récents gardés pour Assist (0 = désactivé, max 20)
Retirer les émojis des réponses
Supprime les émojis avant de répondre ou de lire à voix haute
Activer automatiquement le mode flex sur les interrupteurs
Active automatiquement le mode interrupteur flex sur tous les micromodules et interrupteurs muraux compatibles, y compris les nouveaux appareils
Attribuer automatiquement la pièce la plus proche aux nouveaux appareils BLE/Mesh
Attribue automatiquement aux nouveaux appareils Bluetooth et Mesh sans pièce la pièce Xiaomi et Home Assistant la plus proche selon le signal du proxy, de la passerelle et des appareils voisins
Détecter et ajouter automatiquement les nouveaux appareils BLE/Mesh
Lorsqu'une nouvelle diffusion Bluetooth ou Mesh est détectée, synchronise automatiquement les appareils et clés Xiaomi nouvellement associés, intègre les capteurs non chiffrés et les ajoute à la maison
Auto-réparation des interrupteurs BLE Mesh réinitialisés
Détecte les interrupteurs et relais BLE Mesh connus réinitialisés par appuis répétés, les réassocie via la passerelle Xiaomi la plus proche et restaure nom, pièce et mode flex.""",
    'it': """\
Hub locale xiaomihub
Automatico: attivo se trovato
Hub centrale Xiaomi
Automatico: attivo se trovato
Gateway con root
Automatico: attivo se trovato
Host xiaomihub
Vuoto = cerca automaticamente
Porta MQTT di xiaomihub
0 = predefinita
Hub Aqara
Automatico: attivo se un hub viene trovato o inserito
Indirizzi degli hub Aqara
Hub da aggiungere oltre a quelli trovati, separati da virgole
Chiave LAN Aqara
La password del protocollo LAN che si trova nell'app; vuoto = sola lettura
miio via LAN
Push dal cloud
Richieste al cloud (riserva)
Intervallo di polling (s)
Solo dispositivi senza push; 0 = disattivato
Polling solo senza percorso locale
Niente polling programmato per i dispositivi raggiungibili in locale; solo per quelli solo cloud senza push
Regione del cloud
Usa il Bluetooth di questo host
Scansiona con l'adattatore Bluetooth dell'host di Home Assistant
Timeout della richiesta (s)
Attesa massima su un percorso prima di passare al successivo
Leggi dai percorsi con push
Un percorso che ha appena inviato un push ha lo stato aggiornato; leggerlo non genera traffico verso il dispositivo
Copri le letture lente
Se il primo percorso è più lento del solito, interroga anche il successivo; vince la prima risposta
Copri anche con il cloud
Consuma la quota di richieste al cloud
Errori prima della pausa di un percorso
Durante la pausa si usano subito gli altri percorsi
Pausa del percorso (s)
Poi una richiesta di prova; se riesce, il percorso riprende
Nascondi le entità non standard
Le proprietà specifiche del produttore partono disattivate; attivale in HA se serve
Livello del registro
Attiva il controllo IA
Le richieste IA inviano nomi e stati dei dispositivi consentiti al servizio IA configurato.
Indirizzo del servizio IA
API compatibile con OpenAI; vuoto = cerca solo su questo computer (127.0.0.1:8092, :11434, :1234)
Chiave del servizio IA
Facoltativa; lasciala vuota per un servizio locale senza chiave
Modello IA
Scegli dall'elenco dei modelli del servizio; vuoto = il primo
Consenti all'IA di eseguire azioni
Disattivato = IA, regole e assistente non controllano nulla
Assistente IA
Ogni tanto l'IA cerca azioni sicure sui dispositivi consentiti e le esegue; tutto viene registrato
Intervallo dell'assistente IA (s)
Almeno 300 s
Hub locali
Percorsi di connessione
Cloud Xiaomi
Bluetooth
Instradamento
Entità
Generale
Controllo IA
Automatico
Attivo
Disattivato
Gateway clima ZhongHong
Usa il gateway ZhongHong
Attivo quando e impostato un indirizzo; la rete locale non viene mai scansionata
Trasporto
Usa UDP 43708 (<1 ms) su B17 e firmware locali
Indirizzo del gateway
Inserisci l'IP del gateway; vuoto = disattivato
Porta del gateway
0 = predefinito del protocollo (UDP 43708 / TCP 9999)
Numero del gateway
Indirizzo del gateway (0 su B17; rilevato auto in UDP)
UDP diretto (43708, consigliato)
TCP persistente (9999)
Navigazione pannello
Nascondi scheda Energia
Nascondi la scheda Energia quando non serve (zero carico in background se non configurata)
Nascondi scheda Ecosistemi
Nascondi la scheda multi-ecosistema per una vista solo Mi Home
Nascondi scheda Migrazione
Nascondi l'assistente di migrazione a passaggio completato
Nascondi scheda IA
Nascondi la scheda di controllo IA quando non usata
Protocollo IA
auto sceglie OpenAI, Anthropic o Ollama dall'indirizzo
Temperatura di campionamento
Regola la variabilità (0 a 2; 0 per risposte stabili)
Token massimi in uscita
0 = nessun limite; fino a 32768
Turni di cronologia
Turni recenti mantenuti per Assist (0 = spento, max 20)
Rimuovi emoji dalle risposte
Elimina gli emoji prima di restituire la risposta o leggerla
Attiva automaticamente la modalità flex sugli interruttori
Abilita automaticamente la modalità flex su tutti gli interruttori e relè compatibili, inclusi i nuovi dispositivi
Assegna automaticamente la stanza più vicina ai nuovi dispositivi BLE/Mesh
Assegna automaticamente ai nuovi dispositivi Bluetooth e Mesh senza stanza la stanza Xiaomi e Home Assistant più vicina in base al segnale di proxy, gateway e dispositivi vicini
Rileva e aggiungi automaticamente nuovi dispositivi BLE/Mesh
Quando vengono rilevati nuovi annunci Bluetooth o Mesh nelle vicinanze, sincronizza automaticamente i dispositivi e le chiavi dell'account Xiaomi appena associati, adotta i sensori non crittografati e li registra nella casa
Autoriparazione interruttori BLE Mesh ripristinati
Rileva interruttori e relè BLE Mesh noti ripristinati per errore, li riassocia tramite il gateway Xiaomi più vicino e ripristina nome, stanza e modalità flex.""",
    'ja': """\
xiaomihub ローカルハブ
自動: 見つかればオン
Xiaomi セントラルハブ
自動: 見つかればオン
root 済みゲートウェイ
自動: 見つかればオン
xiaomihub のホスト
空欄 = 自動で検索
xiaomihub の MQTT ポート
0 = 既定
Aqara ハブ
自動: ハブが見つかった、または入力されていればオン
Aqara ハブのアドレス
自動検出されたもの以外に追加するハブ(カンマ区切り)
Aqara LAN キー
アプリにある LAN プロトコルのパスワード。空欄 = 読み取りのみ
LAN 経由の miio
クラウドプッシュ
クラウドへのリクエスト(予備)
ポーリング間隔(秒)
プッシュのないデバイスのみ。0 = オフ
ローカル経路がないときだけポーリング
ローカルで到達できるデバイスは定期ポーリングしない。プッシュのないクラウド専用デバイスのみポーリング
クラウドのリージョン
このホストの Bluetooth を使う
Home Assistant ホストの Bluetooth アダプターでスキャンする
リクエストのタイムアウト(秒)
次の経路へ切り替えるまでに、ひとつの経路で待つ最長時間
プッシュのある経路から読む
直前にプッシュした経路は最新の状態を持っており、読み取ってもデバイスへの通信は発生しない
遅い読み取りを並行して補う
最初の経路がいつもより遅いときは次の経路にも同時に問い合わせ、先に返った方を使う
クラウドも並行読み取りに使う
クラウドのリクエスト枠を消費する
経路を停止するまでの失敗回数
停止中はすぐ他の経路を使う
経路の停止時間(秒)
その後一度だけ試し、成功すれば再開する
非標準のエンティティを隠す
メーカー独自のプロパティは無効の状態で始まる。必要なら HA で有効にする
ログレベル
AI コントロールをオンにする
AI へのリクエストには、AI に許可したデバイスの名前と状態が含まれ、設定した AI サービスへ送信されます。
AI サービスのアドレス
OpenAI 互換 API。空欄 = このコンピューターだけを検索(127.0.0.1:8092、:11434、:1234)
AI サービスのキー
任意。キー不要のローカルサービスなら空欄のまま
AI モデル
サービスのモデル一覧から選ぶ。空欄 = 先頭のもの
AI の操作を許可する
オフ = AI、ルール、執事は何も操作しない
AI 執事
ときどき AI が許可されたデバイスで安全な操作を探して実行する。すべて監査に記録される
AI 執事の間隔(秒)
300 秒以上
ローカルハブ
接続経路
Xiaomi クラウド
Bluetooth
ルーティング
エンティティ
一般
AI コントロール
自動
オン
オフ
ZhongHong エアコンゲートウェイ
ZhongHong ゲートウェイを使う
アドレスを設定すると有効。LAN はスキャンしません
通信方式
B17 などローカル機では UDP 43708 (<1 ms) を使用
ゲートウェイのアドレス
ゲートウェイの IP を入力。空欄 = オフ
ゲートウェイのポート
0 = プロトコル既定 (UDP 43708 / TCP 9999)
ゲートウェイ番号
ゲートウェイアドレス (B17 は 0; UDP は自動検出)
UDP 直結 (43708, 推奨)
TCP 常時接続 (9999)
パネルナビゲーション
「エネルギー」タブを非表示
電力パネルを使わない場合は非表示にできます（未設定時はバックグラウンド負荷ゼロ）
「エコシステム」タブを非表示
Mi Home デバイスのみ管理する場合にマルチエコシステムタブを非表示
「移行」タブを非表示
移行完了後に移行アシスタントタブを非表示
「AI」タブを非表示
AI 制御を使わない場合に非表示
AI プロトコル
auto はアドレスから OpenAI / Anthropic / Ollama を自動判別します
サンプリング温度
応答のランダム性を調整します（0 から 2、0 で安定した出力）
最大出力トークン数
0 = 無制限、上限 32768
会話履歴のターン数
Assist で保持する直近ターン数（0 = オフ、最大 20）
応答から絵文字を除去
回答返却や音声読み上げの前に絵文字を取り除きます
スイッチのフレックスモードを自動有効化
対応するすべてのリレー・壁スイッチを自動でフレックス/凌動モードに設定し、新規追加デバイスにも適用します
新規 BLE/Mesh デバイスを最寄りの部屋に自動割り当て
最も強い Bluetooth プロキシ、ゲートウェイ、周辺デバイスの信号強度をもとに、未割り当ての新規 BLE/Mesh デバイスを最寄りの Xiaomi アカウントと Home Assistant の部屋に自動設定します
新しい BLE/Mesh デバイスを自動検出して参加
周辺で新しい Bluetooth または Mesh ブロードキャストを検出すると、新しくペアリングされた Xiaomi アカウントのデバイスと鍵を自動同期し、暗号化されていないセンサーも自動で家庭に登録します
リセットされた BLE Mesh スイッチを自動修復
連続操作などで初期化された既知の BLE Mesh スイッチ・リレーを検知し、最寄りの Xiaomi ゲートウェイ経由で自動再ペアリングして名前・部屋・フレックスモードを復元します。""",
}
