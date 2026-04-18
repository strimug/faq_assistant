# Развёртывание Sunrise на сервер: пошаговая инструкция «с нуля»

Этот документ рассчитан на человека, который **редко настраивает серверы**. Термины по ходу объясняются; команды можно копировать и выполнять по порядку.

**Примеры доменов в тексте:** фронтенд — `https://ai-iskra.ru/sunrise/` (страница с чатом), API (backend) — `https://ai-waiter.ru/sunrise/...`. Если у вас другие домены — **замените** их везде одинаково (в DNS, Nginx, `.env`, в `index.html`).

**Фактическое развёртывание этого проекта:**

| Параметр | Значение |
|----------|----------|
| **IP сервера с backend** | `80.93.63.242` |
| **Каталог проекта на сервере (backend, venv, `.env`, индекс)** | `/var/www/sunrise` |
| **DNS** | **A-запись** для **`ai-waiter.ru`** указывает на **`80.93.63.242`** |
| **Фронтенд в продакшене** | **`https://ai-iskra.ru/sunrise/`** (размещён отдельно на хостинге **ai-iskra.ru**) |

Фронтенд и API могут быть на **разных** машинах: главное — в DNS и Nginx совпадают домены, в **`.env`** на API задан верный **`CORS_ORIGINS`** под origin страницы на **ai-iskra.ru**, а в **`index.html`** на проде — верный **`meta api-base`** на **ai-waiter.ru**.

**ОС и ПО:** Ubuntu **22.04** или **24.04**, веб-сервер **Nginx**, сертификаты **Let’s Encrypt** через **Certbot**. Путь **`/var/www/sunrise`** на VPS с API — рабочий каталог проекта; при другой схеме пути должны **совпадать** в командах и в конфигурации.

---

## Содержание

1. [Что мы строим простыми словами](#1-что-мы-строим-простыми-словами)
2. [Мини-словарь](#2-мини-словарь)
3. [Что должно быть готово до сервера](#3-что-должно-быть-готово-до-сервера)
4. [DNS: привязать домены к IP](#4-dns-привязать-домены-к-ip)
5. [Сервер для API (ai-waiter.ru): от нуля до работающего чата](#5-сервер-для-api-ai-waiterru-от-нуля-до-работающего-чата)
6. [Сервер для страницы (ai-iskra.ru)](#6-сервер-для-страницы-ai-iskraru)
7. [Связать фронт и API: meta `api-base`](#7-связать-фронт-и-api-meta-api-base)
8. [CORS — зачем и что прописать](#8-cors--зачем-и-что-прописать)
9. [Финальный чеклист](#9-финальный-чеклист)
10. [Как обновлять проект потом](#10-как-обновлять-проект-потом)
11. [Шпаргалка URL](#11-шпаргалка-url)
12. [Безопасность](#12-безопасность)

---

## 1. Что мы строим простыми словами

У проекта две части:

| Часть | Где живёт | Что это |
|--------|-----------|---------|
| **Фронтенд** | `https://ai-iskra.ru/sunrise/...` | Обычные файлы (в первую очередь `index.html`): браузер их **скачивает** и показывает страницу с чатом. |
| **Backend (API)** | `https://ai-waiter.ru/sunrise/...` | Программа на Python (FastAPI), которая **принимает** запросы «напиши ответ на вопрос», лезет в базу FAQ (RAG), вызывает нейросеть и **отдаёт** JSON с ответом. |

**Почему два домена?** Так удобно разделить «сайт с картинками» и «машину с API». Главный технический нюанс: для браузера это **два разных сайта** (два *origin*). Поэтому на сервере API нужно явно разрешить запросы с `ai-iskra.ru` — это настраивается переменной **`CORS_ORIGINS`** (об этом ниже). Если в **`.env`** указано **`ENV=production`**, приложение **не запустится** без явного `CORS_ORIGINS` (пусто или `*` — ошибка). В production по умолчанию **выключены** `/docs`, `/redoc`, `/openapi.json`; чтобы снова открыть Swagger наружу, задайте **`EXPOSE_OPENAPI=true`**.

**Схема потока:**

```
Пользователь открывает страницу
    → https://ai-iskra.ru/sunrise/ (или …/sunrise/index.html)
Страница в браузере отправляет сообщение в чат
    → POST https://ai-waiter.ru/sunrise/chat
На ai-waiter.ru стоит Nginx: он принимает HTTPS и пересылает запрос
    → внутрь машины на http://127.0.0.1:8000/... (там крутится uvicorn + FastAPI)
```

**Важно про путь `/sunrise`:** снаружи все адреса API выглядят как `.../sunrise/chat`, `.../sunrise/health`. Внутри приложение по-прежнему «видит» пути **`/chat`**, **`/health`** без префикса — префикс снимает Nginx. В `.env` на сервере API задаётся **`FASTAPI_ROOT_PATH=/sunrise`**, чтобы при включённой документации в Swagger (`/sunrise/docs`) ссылки были правильными.

---

## 2. Мини-словарь

- **VPS** — виртуальный сервер в интернете (у него есть **публичный IP**).
- **DNS, A-запись** — настройка у регистратора домена: «имя `ai-waiter.ru` указывает на IP такого-то сервера».
- **SSH** — удалённый вход на сервер в терминале (обычно порт **22**).
- **Nginx** — программа, которая принимает запросы на **80** (HTTP) и **443** (HTTPS) и либо отдаёт файлы, либо **проксирует** (пересылает) запросы во внутреннее приложение.
- **HTTPS / TLS / SSL** — шифрованное соединение; сертификат чаще всего бесплатный от **Let’s Encrypt**, ставится через **Certbot**.
- **Firewall (фаервол)** — что можно подключаться из интернета: обычно открывают **22**, **80**, **443**; порт **8000** наружу **не открывают** — API доступен только через Nginx.
- **venv** — изолированная папка с Python-пакетами проекта, чтобы не ломать системный Python.
- **systemd** — подсистема Linux, которая может **автоматически запускать** ваш API при загрузке сервера и перезапускать при сбое.
- **uvicorn** — сервер, который запускает FastAPI-приложение и слушает указанный порт (у нас **127.0.0.1:8000** — только с самой машины, не из интернета напрямую).
- **CORS** — правила браузера: может ли страница с одного домена вызывать API на другом. Если не настроить — в консоли браузера будут ошибки CORS, чат не заработает.

---

## 3. Что должно быть готово до сервера

1. **Два домена** (или один для фронта и один для API — как в примере) и доступ к панели DNS у регистратора.
2. **VPS** с Ubuntu 22.04/24.04: вы знаете **IP** и умеете зайти по SSH (логин, пароль или ключ).
3. На локальном компьютере **работает проект** (или вы готовы залить код через `git clone`).
4. Файл **`.env`** с ключами (**OpenRouter**, **BotHub** и т.д.) — см. **`env.example`** и **`README.md`**. На сервер `.env` кладёте **вручную** (или через секреты хостинга); **в Git его не коммитьте**.

Рекомендуемый пользователь на сервере для деплоя — например **`deploy`** (не обязательно root для запуска сервиса). Ниже команды с `sudo` там, где нужны права администратора.

---

## 4. DNS: привязать домены к IP

Сделайте у регистратора домена (в разделе DNS):

1. **A-запись** для **`ai-waiter.ru`** → **IP** VPS, где будет **backend** и Nginx для API.  
   **Сейчас для Sunrise:** **`ai-waiter.ru` → `80.93.63.242`** (тот же сервер, где лежит проект в **`/var/www/sunrise`**).
2. **A-запись** (или другая настройка) для **`ai-iskra.ru`** → **IP** или хостинг, где раздаётся **статика** фронта. У этого проекта фронт открывается по **`https://ai-iskra.ru/sunrise/`** — DNS для **ai-iskra.ru** настраивается у того провайдера, который обслуживает эту зону (не обязательно тот же IP, что у API).

Если используете **`www`**, добавьте A или CNAME для `www.ai-waiter.ru` и `www.ai-iskra.ru` так, как советует ваш регистратор.

**Подождите распространения DNS** (от нескольких минут до пары часов). Проверка с вашего компьютера:

```bash
ping -c 2 ai-waiter.ru
ping -c 2 ai-iskra.ru
```

Для **ai-waiter.ru** в актуальной схеме должен отвечать **`80.93.63.242`** (или ответ хоста с этим адресом). Для **ai-iskra.ru** — IP вашего хостинга статики.

---

## 5. Сервер для API (ai-waiter.ru): от нуля до работающего чата

Здесь по шагам: доступ, пакеты, код, виртуальное окружение, `.env`, индекс FAISS, systemd, Nginx, HTTPS, проверка.

### Шаг 5.1. Зайти на сервер по SSH

Пример (подставьте пользователя; для текущего VPS API — IP **`80.93.63.242`**):

```bash
ssh deploy@80.93.63.242
```

Если первый раз — согласитесь с отпечатком ключа (`yes`).

### Шаг 5.2. Открыть порты в фаерволе

Нужно извне: **22** (SSH), **80** (HTTP), **443** (HTTPS). Порт **8000** наружу **не открывать**.

Если используется `ufw`:

```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
sudo ufw status
```

(Если Nginx ещё не установлен, правило для Nginx можно добавить после установки — см. ниже.)

### Шаг 5.3. Установить программы

```bash
sudo apt update
sudo apt install -y git python3 python3-venv nginx certbot python3-certbot-nginx
```

Кратко:

- **git** — скачать репозиторий.
- **python3**, **python3-venv** — Python и виртуальное окружение.
- **nginx** — веб-сервер и прокси.
- **certbot** + плагин **python3-certbot-nginx** — бесплатные HTTPS-сертификаты и правка конфига Nginx.

### Шаг 5.4. Положить код проекта на сервер

Каталог на сервере с API: **`/var/www/sunrise`** (так развёрнут backend этого проекта). Варианты попадания кода туда:

**Вариант A — через git:**

```bash
sudo mkdir -p /var/www
sudo chown deploy:deploy /var/www
cd /var/www
git clone https://ВАШ_РЕПОЗИТОРИЙ/Sunrise.git sunrise
cd sunrise
```

**Вариант B — скопировать папку с компьютера** (с Mac/Linux, из папки с проектом):

```bash
rsync -avz --exclude 'venv' --exclude '.git' ./ deploy@80.93.63.242:/var/www/sunrise/
```

Дальше в инструкции считаем, что корень проекта — **`/var/www/sunrise`**.

### Шаг 5.5. Создать виртуальное окружение и поставить зависимости

```bash
cd /var/www/sunrise
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt
```

**Зачем venv:** все библиотеки проекта ставятся в `venv/`, не смешиваются с системным Python.

### Шаг 5.6. Файл `.env` на сервере

1. Скопируйте на сервер ваш локальный `.env` или создайте файл **`/var/www/sunrise/.env`** по образцу **`env.example`** / **`README.md`**.
2. Ограничьте права (чтобы посторонние пользователи на сервере не читали ключи):

```bash
chmod 600 /var/www/sunrise/.env
```

3. **Обязательно добавьте** (или допишите) строки для продакшена за Nginx с префиксом `/sunrise`:

```env
ENV=production
FASTAPI_ROOT_PATH=/sunrise
CORS_ORIGINS=https://ai-iskra.ru

# опционально: снова включить Swagger/OpenAPI наружу (в ENV=production по умолчанию выключено)
# EXPOSE_OPENAPI=true

# опционально: лимиты и длина сообщения (см. backend/app.py)
# RATE_LIMIT_CHAT=40/minute
# RATE_LIMIT_HEALTH=120/minute
# CHAT_MESSAGE_MAX_LENGTH=4000
```

- **`ENV=production`** — жёсткий режим: обязателен явный **`CORS_ORIGINS`** (не пустой и не `*`), общие ошибки без деталей, OpenAPI по умолчанию скрыт.
- **`FASTAPI_ROOT_PATH`** — FastAPI «знает», что снаружи у API префикс `/sunrise`, и строит правильные URL в документации (когда она включена).
- **`CORS_ORIGINS`** — с какого **точного** адреса фронта разрешены запросы браузера. Если открываете сайт и как **`https://www.ai-iskra.ru`**, добавьте его **через запятую**:

```env
CORS_ORIGINS=https://ai-iskra.ru,https://www.ai-iskra.ru
```

Без правильного `CORS_ORIGINS` браузер **заблокирует** ответ API. **Локальная разработка:** не задавайте `ENV=production` (или используйте другое значение) — тогда допустимы `CORS_ORIGINS=*` или пусто.

### Шаг 5.7. Построить RAG-индекс (FAISS)

На сервере должны быть **`data/faqs.json`** и после сборки — **`data/faiss_index.bin`**, **`data/faqs_metadata.npy`**.

Из корня проекта:

```bash
cd /var/www/sunrise
./venv/bin/python -m backend.build_index
```

**Если индекс уже собран** на другой машине — можно **скопировать** готовые `data/faiss_index.bin` и `data/faqs_metadata.npy` вместо повторного запуска (главное — совместимость версий данных и FAQ).

### Шаг 5.8. Проверить API вручную (до systemd)

Одноразовый запуск (для отладки; в продакшене используйте systemd из следующего шага):

```bash
cd /var/www/sunrise
set -a && source .env && set +a
./venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

В другом окне SSH:

```bash
curl -s http://127.0.0.1:8000/health
```

Если видите успешный ответ — backend поднялся. Остановите тестовый uvicorn (**Ctrl+C**).

### Шаг 5.9. Автозапуск через systemd

**Зачем:** чтобы после перезагрузки сервера API сам поднимался и при падении перезапускался.

Создайте файл **`/etc/systemd/system/sunrise.service`** (через `sudo nano` или `sudo vim`). Пользователь **`deploy`** и путь **`/var/www/sunrise`** замените на свои, если меняли:

```ini
[Unit]
Description=Sunrise FAQ RAG API (ai-waiter.ru)
After=network.target

[Service]
Type=simple
User=root
Group=root
WorkingDirectory=/var/www/sunrise
EnvironmentFile=/var/www/sunrise/.env
ExecStart=/var/www/sunrise/venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --workers 1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Затем:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now sunrise.service
sudo systemctl status sunrise.service
curl -s http://127.0.0.1:8000/health
```

Если `status` показывает ошибку — смотрите лог:

```bash
journalctl -u sunrise.service -e --no-pager
```

### Шаг 5.10. Nginx: снаружи `/sunrise/`, внутрь без префикса

Создайте конфиг, например **`/etc/nginx/sites-available/sunrise-api`** (имя файла любое), с содержимым:

```nginx
server {
    listen 80;
    server_name ai-waiter.ru www.ai-waiter.ru;

    # согласуйте с CHAT_MESSAGE_MAX_LENGTH (запас на JSON-обёртку)
    client_max_body_size 512k;

    location /sunrise/ {
        proxy_pass http://127.0.0.1:8000/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # редирект с корня API-домена (не на /docs — в production документация может быть выключена)
    location = / {
        return 302 https://$host/sunrise/health;
    }
}
```

**Почему в `proxy_pass` URL заканчивается на `/`:** Nginx **отрезает** префикс `/sunrise/` и передаёт в приложение путь **`/chat`**, **`/health`** и т.д., как ожидает FastAPI.

Включите сайт и проверьте синтаксис:

```bash
sudo ln -sf /etc/nginx/sites-available/sunrise-api /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

После следующего шага (HTTPS) в этом же `server` появятся строки **`listen 443 ssl`** и пути к сертификатам — их добавит **certbot**.

### Шаг 5.11. HTTPS (Let’s Encrypt)

```bash
sudo certbot --nginx -d ai-waiter.ru -d www.ai-waiter.ru
```

Следуйте вопросам на экране (email, согласие). Certbot поправит Nginx для **HTTPS**.

Проверка:

```bash
curl -s https://ai-waiter.ru/sunrise/health
curl -s -X POST https://ai-waiter.ru/sunrise/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"тест","top_k":3}'
```

Документация API в браузере: **https://ai-waiter.ru/sunrise/docs**

---

## 6. Сервер для страницы (ai-iskra.ru)

Нужно, чтобы по адресу **`https://ai-iskra.ru/sunrise/`** (и при необходимости **`…/sunrise/index.html`**) браузер получал ваш **`frontend/index.html`** (и остальные файлы из `frontend/`, если они есть). **Сейчас** фронтенд проекта размещён на **`https://ai-iskra.ru/sunrise/`**; дальше — общая схема, если вы настраиваете или переносите статику сами.

### Вариант A: один VPS на оба домена

На **том же** сервере добавьте второй `server` в Nginx (отдельный файл в `sites-available`, затем ссылка в `sites-enabled`).

Пример: статика лежит в **`/var/www/iskra-static/sunrise/`** (внутри — `index.html`).

```bash
sudo mkdir -p /var/www/iskra-static/sunrise
sudo rsync -a /var/www/sunrise/frontend/ /var/www/iskra-static/sunrise/
sudo chown -R www-data:www-data /var/www/iskra-static
```

Конфиг Nginx для `ai-iskra.ru`:

```nginx
server {
    listen 80;
    server_name ai-iskra.ru www.ai-iskra.ru;
    root /var/www/iskra-static;

    location /sunrise/ {
        try_files $uri $uri/ =404;
    }

    location = /sunrise {
        return 302 https://$host/sunrise/index.html;
    }
}
```

Проверка и перезагрузка:

```bash
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d ai-iskra.ru -d www.ai-iskra.ru
```

### Вариант B: отдельный VPS только под фронт

Логика та же: Nginx (или другой веб-сервер), папка с файлами из **`frontend/`**, URL **`/sunrise/`**, HTTPS.

### Как убедиться, что путь правильный

На сервере должен существовать файл:

`/var/www/iskra-static/sunrise/index.html`

(если вы меняли `root` — путь к файлу будет другим, но в URL по-прежнему **`/sunrise/index.html`** относительно `root`).

---

## 7. Связать фронт и API: meta `api-base`

Страница на **ai-iskra.ru** должна **знать**, куда слать запросы чата. В том **`index.html`**, который реально отдаётся пользователю с ai-iskra, в `<head>` должна быть строка (**без** слэша в конце URL):

```html
<meta name="api-base" content="https://ai-waiter.ru/sunrise" />
```

Скрипт чата собирает адрес как `API_BASE + "/chat"` → получается **`https://ai-waiter.ru/sunrise/chat`**, что совпадает с Nginx на ai-waiter.

**Локальная разработка:** обычно оставляют `http://127.0.0.1:8000` (без `/sunrise`, если локально без префикса). Для продакшена удобно держать **отдельную** копию `index.html` или собирать шаблон с подстановкой URL.

---

## 8. CORS — зачем и что прописать

Браузер считает **`https://ai-iskra.ru`** и **`https://ai-waiter.ru`** разными сайтами. Запрос из JavaScript со страницы iskra на API waiter — **кросс-доменный**. Сервер API должен в ответе явно сказать: «ответы для страниц с **такого-то** origin разрешены». Это делает FastAPI, когда в **`.env`** на **ai-waiter** указано:

```env
CORS_ORIGINS=https://ai-iskra.ru
```

При **`ENV=production`** пустой или `*` в `CORS_ORIGINS` приведёт к **ошибке при старте** приложения (так задумано для безопасности).

Если что-то не работает: в браузере **F12** → вкладка **Network** → запрос к `/sunrise/chat` → смотрите ответ **OPTIONS** и заголовки вроде **`Access-Control-Allow-Origin`**.

Дополнительно:

- Не выкладывайте **`.env`** в публичный репозиторий.
- **`chmod 600 .env`** на сервере.
- Ключи API храните только на машине с backend.

---

## 9. Финальный чеклист

**На ai-waiter.ru (backend)**

- [ ] Сервис запущен: `sudo systemctl status sunrise` — active.
- [ ] Локально на сервере: `curl -s http://127.0.0.1:8000/health` — OK.
- [ ] В `.env`: `ENV=production`, `FASTAPI_ROOT_PATH=/sunrise`, `CORS_ORIGINS` — явный список **https://** фронта (не `*`).
- [ ] При необходимости Swagger: `EXPOSE_OPENAPI=true`.
- [ ] В Nginx: `location /sunrise/` и `proxy_pass http://127.0.0.1:8000/;` (**слэш** в конце `proxy_pass` важен).
- [ ] Снаружи: `https://ai-waiter.ru/sunrise/health` и `POST .../sunrise/chat` работают.

**На ai-iskra.ru (frontend)**

- [ ] Открывается **`https://ai-iskra.ru/sunrise/`** (или **…/sunrise/index.html**).
- [ ] В этом `index.html`: `<meta name="api-base" content="https://ai-waiter.ru/sunrise" />`.
- [ ] HTTPS включён.

**В браузере**

- [ ] Открыть страницу чата, отправить сообщение — ответ приходит **без** ошибки CORS в консоли.

---

## 10. Как обновлять проект потом

**Backend**

```bash
cd /var/www/sunrise
git pull
./venv/bin/pip install -r requirements.txt
./venv/bin/python -m backend.build_index
sudo systemctl restart sunrise
```

`build_index` — только если менялись FAQ или логика индекса.

**Frontend**

Залить обновлённые файлы из `frontend/` в каталог статики на **том хостинге, откуда открывается** `https://ai-iskra.ru/sunrise/` (если фронт не на том же VPS, что API — это **не** каталог `/var/www/sunrise` на `80.93.63.242`). В примере из [раздела 6](#6-сервер-для-страницы-ai-iskraru) статика лежала в `/var/www/iskra-static/sunrise/`. Если поменялся только URL API — достаточно поправить **`meta api-base`** в `index.html`.

---

## 11. Шпаргалка URL

| Назначение | URL |
|------------|-----|
| Страница с чатом | `https://ai-iskra.ru/sunrise/` (или `…/sunrise/index.html`) |
| Чат (POST JSON) | `https://ai-waiter.ru/sunrise/chat` |
| Проверка «жив ли API» | `https://ai-waiter.ru/sunrise/health` |
| Swagger (интерактивная документация API) | `https://ai-waiter.ru/sunrise/docs` — только если в `.env` задано **`EXPOSE_OPENAPI=true`** (в `ENV=production` по умолчанию выключено) |

---

## 12. Безопасность

Расширенный чеклист (фаервол, секреты, лимиты, действия при инциденте): **[SECURITY.md](SECURITY.md)**.








cd "/Users/kangaroo/Documents/Kangaroo/ИИ/ИИ Официант/"
rsync -avz --exclude='venv' --exclude='node_modules'  --exclude='chroma_db' --exclude='*.log'  --exclude='cli_log.txt' --exclude='log.txt' --exclude='log_base.txt' --exclude='.git' "MCPAGENTv3 (Github)/" root@80.93.63.242:~/rest1-ai-waiter-ru/


cd "/Users/kangaroo/Downloads/ПРОМПТ/ПРОГРАММЫ/"
rsync -avz --exclude='venv' --exclude='.env' "PEcf11 FAQ ассистент/sunrise/" root@80.93.63.242:/var/www/sunrise


scp root@80.93.63.242:/var/www/sunrise/.env "/Users/kangaroo/Downloads/ПРОМПТ/ПРОГРАММЫ/PEcf11 FAQ ассистент/sunrise/1.env" 