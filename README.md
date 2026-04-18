## FAQ-ассистент с RAG (FAISS), OpenRouter и BotHub

Пример проекта FAQ-ассистента для сайта гостиницы: 
За счёт автоматизации ответов на вопросы клиентов через ИИ-Ассистента хозяин гостиницы может убрать с себя до 90% вопросов желающих забронировать отель клиентов. Кроме того, ИИ-Ассистент работает 24/7 что позволяет быстро дать ответ клиенту в любое время вне зависимости от тото, может ли сам хозяин гостиницы ответить, или нет.


Технология:   данные FAQ → RAG через FAISS → backend на FastAPI → виджет чата на фронтенде. **Эмбеддинги** (индекс и запросы) считаются только через **BotHub** `/embeddings`. **Чат** — через **OpenRouter**; при заданном **BotHub** для чата — до 10 попыток чередования OpenRouter ↔ BotHub (как в MCPAGENTv3).



### Структура проекта

- `backend/`
  - `app.py` — FastAPI-сервер, эндпоинт `/chat`, поиск по FAISS и вызов LLM через `llm_client.py`.
  - `llm_client.py` — эмбеддинги только BotHub; чат OpenRouter и при наличии ключа — fallback BotHub.
  - `build_index.py` — скрипт построения RAG-индекса из FAQ-данных.
  - `rag_index.py` — функции загрузки индекса и поиска похожих ответов.
- `data/`
  - `faqs.json` — пример данных FAQ (вопрос–ответ).
  - `faiss_index.bin`, `faqs_metadata.npy` — будут созданы скриптом `build_index.py`.
- `frontend/`
  - `index.html` — простая страница с виджетом чата.
- `requirements.txt` — зависимости Python.

### Подготовка окружения

1. Установите Python 3.10+.
2. В корне проекта создайте файл `.env` (см. также `env.example`):

```env
OPENROUTER_API_KEY=ваш_ключ_openrouter
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_CHAT_MODEL=openai/gpt-4o-mini

# обязательно для RAG: эмбеддинги только через BotHub
BOTHUB_API_KEY=ваш_ключ_bothub
BOTHUB_BASE_URL=https://bothub.chat/api/v2/openai/v1
BOTHUB_CHAT_MODEL=gemini-3-flash-preview
BOTHUB_EMBEDDING_MODEL=text-embedding-3-small

TEMPERATURE=0.2
TOP_P=1.0
MAX_TOKENS=1200
```

3. Установите зависимости:

```bash
pip install -r requirements.txt
```

### 1. Подготовка данных и построение RAG-индекса (FAISS)

Отредактируйте `data/faqs.json` под свой бизнес (список объектов `{ "question": "...", "answer": "..." }`).

Затем запустите скрипт построения индекса:

```bash
python -m backend.build_index
```

Скрипт:
- посчитает эмбеддинги для текстов `вопрос + ответ` только через BotHub (модель `BOTHUB_EMBEDDING_MODEL`);
- создаст FAISS-индекс `faiss_index.bin`;
- сохранит метаданные вопросов/ответов в `faqs_metadata.npy`.

### 2. Запуск backend-сервера

Рекомендуется скрипт из корня проекта (всегда берёт `venv`, даже если в `PATH` раньше стоит системный `uvicorn`):

```bash
./run_server.sh
```

Вручную из venv:

```bash
source venv/bin/activate   # затем проверьте: which uvicorn → .../Sunrise/venv/bin/uvicorn
python -m uvicorn backend.app:app --reload --host 0.0.0.0 --port 8000
```

Если после `activate` команда `which uvicorn` всё ещё указывает на `/Library/Frameworks/...`, используйте `./run_server.sh` или `./venv/bin/python -m uvicorn ...`.

Эндпоинты:
- `POST /chat` — основной чат с RAG:
  - вход: JSON `{ "message": "текст вопроса", "top_k": 3 }`;
  - выход: `{ "answer": "...", "context": [ { "question": "...", "answer": "..." }, ... ] }`.
- `GET /health` — проверка статуса.

### 3. Frontend-виджет чата

Файл `frontend/index.html` содержит:
- плавающую кнопку-виджет (`chat-launcher`) в правом нижнем углу;
- всплывающее окно чата с историей сообщений, индикатором печати и отправкой запросов на `http://localhost:8000/chat`.

Чтобы протестировать локально:

1. Убедитесь, что backend запущен на `http://localhost:8000`.
2. Откройте файл `frontend/index.html` в браузере (двойной клик или через локальный web-server).
3. Нажмите на круглую кнопку с иконкой 💬 и задайте вопрос.

### Как это работает (коротко)

1. **Данные FAQ** (`data/faqs.json`) → скрипт `backend/build_index.py` создаёт эмбеддинги и FAISS-индекс.
2. **Запрос пользователя** → backend (`/chat`) получает текст, считает эмбеддинг на BotHub, ищет ближайшие FAQ в FAISS.
3. **RAG**: найденные FAQ передаются в `system + user` промпт; ответ генерирует модель из `OPENROUTER_CHAT_MODEL` (при сбоях — чередование с BotHub для чата).
4. Модель генерирует короткий ответ на русском, используя контекст FAQ, и возвращает его во фронтенд-виджет.

### Развёртывание на VPS

Полная инструкция: **[DEPLOY.md](DEPLOY.md)** (схема **фронт** `ai-iskra.ru/sunrise/`, **API** `ai-waiter.ru/sunrise/`, Nginx, CORS, HTTPS).

В продакшене в `index.html` на стороне фронта: `<meta name="api-base" content="https://ai-waiter.ru/sunrise" />` (см. DEPLOY.md).

### Безопасность

Кратко про риски, чеклист для VPS и ключей: **[SECURITY.md](SECURITY.md)**.

На продакшене в **`.env`** API задайте **`ENV=production`** и явный **`CORS_ORIGINS`** (см. DEPLOY); иначе при `ENV=production` без валидного CORS приложение не запустится.


