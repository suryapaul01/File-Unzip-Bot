from pymongo import MongoClient
from config import MONGODB_URI, DATABASE_NAME

# MongoDB Client (connects lazily; init_db checks the connection)
client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=20000)
db = client[DATABASE_NAME]

# Collections
users_collection = db['users']
downloads_collection = db['downloads']
subscriptions_collection = db['subscriptions']
force_sub_channels_collection = db['force_sub_channels']
bot_config_collection = db['bot_config']
redeem_codes_collection = db['redeem_codes']
ongoing_processes_collection = db['ongoing_processes']
user_settings_collection = db['user_settings']


def init_db():
    """Check the connection and create indexes"""
    try:
        client.admin.command("ping")
    except Exception as e:
        raise SystemExit(
            f"❌ Could not connect to MongoDB: {e}\n"
            "Check MONGODB_URI, and in MongoDB Atlas allow this server's IP "
            "(Network Access → 0.0.0.0/0 for Koyeb/Heroku)."
        )

    users_collection.create_index("id", unique=True)
    force_sub_channels_collection.create_index("channel_id", unique=True)
    bot_config_collection.create_index("setting_name", unique=True)
    redeem_codes_collection.create_index("code", unique=True)
    ongoing_processes_collection.create_index("user_id")
    user_settings_collection.create_index("user_id", unique=True)

    print("MongoDB initialized successfully!")


def get_db():
    """Get database instance"""
    return db
