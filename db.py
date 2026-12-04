
import os
import mysql.connector
from dotenv import load_dotenv

# Load database environment variables
load_dotenv()


# MySQL database connection
def get_db_connection():
    connection = mysql.connector.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME", "KCommercial_Finace"),
        port=int(os.getenv("DB_PORT", "3306"))
    )

    return connection
