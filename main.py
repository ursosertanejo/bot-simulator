import asyncio
import threading
from web import app
from bot import main as bot_main, init_db

def run_web():
    app.run(host='0.0.0.0', port=8080, debug=False, use_reloader=False)

if __name__ == '__main__':
    init_db()
    # Web server em thread separada
    t = threading.Thread(target=run_web, daemon=True)
    t.start()
    print('✅ Dashboard rodando em http://localhost:8080')
    print('🤖 Bot iniciado — monitorando tokens...')
    # Bot async no main thread
    asyncio.run(bot_main())
