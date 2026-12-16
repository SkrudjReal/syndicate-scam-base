from pyrogram import Client

from dotenv import load_dotenv

import os

load_dotenv('settings.env')

api_id = os.getenv("API_ID")
api_hash = os.getenv("API_HASH")
phone_number = os.getenv("PHONE_NUMBER")
print(api_id, api_hash, phone_number)
app = Client('ses', api_id=api_id, api_hash=api_hash, phone_number=phone_number)

app.start()

print(app.get_me())

