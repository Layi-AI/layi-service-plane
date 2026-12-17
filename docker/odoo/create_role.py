"""Use the ephemeral bootstrap admin once to create the restricted runtime role."""
import os
import psycopg2
from psycopg2 import sql

connection = psycopg2.connect(host='service-db', dbname='postgres',
                              user=os.environ['ODOO_BOOTSTRAP_DB_USER'], password=os.environ['ODOO_BOOTSTRAP_DB_PASSWORD'],
                              port=5432)
connection.autocommit = True
try:
    with connection.cursor() as cursor:
        cursor.execute('SELECT 1 FROM pg_roles WHERE rolname = %s', (os.environ['ODOO_POSTGRES_USER'],))
        found = cursor.fetchone()
        if not found:
            cursor.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %s').format(
                sql.Identifier(os.environ['ODOO_POSTGRES_USER']),), (os.environ['ODOO_POSTGRES_PASSWORD'],))
            print('Created fresh restricted synthetic role', flush=True)
        cursor.execute('SELECT rolname FROM pg_roles WHERE rolname = %s AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole',
                       (os.environ['ODOO_POSTGRES_USER'],))
        assert cursor.fetchone()
        cursor.execute('SELECT 1 FROM pg_database WHERE datname = %s', (os.environ['LAYI_ODOO_DB_NAME'],))
        if not cursor.fetchone():
            cursor.execute(sql.SQL('CREATE DATABASE {} OWNER {} TEMPLATE template0 ENCODING \'UTF8\'').format(
                sql.Identifier(os.environ['LAYI_ODOO_DB_NAME']), sql.Identifier(os.environ['ODOO_POSTGRES_USER']),
            ))
        # Ordinary runtime never needs CREATEDB; only this bootstrapping role creates and owns setup.
finally:
    connection.close()
with psycopg2.connect(host='service-db', dbname=os.environ['LAYI_ODOO_DB_NAME'],
                      user=os.environ['ODOO_POSTGRES_USER'], password=os.environ['ODOO_POSTGRES_PASSWORD'], port=5432) as connection:
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_get_userbyid(d.datdba), r.rolsuper, r.rolcreatedb, r.rolcreaterole FROM pg_database d JOIN pg_roles r ON d.datdba = r.oid WHERE d.datname = current_database()')
        owner, superuser, createdb, create_role = cursor.fetchone()
        if owner != os.environ['ODOO_POSTGRES_USER'] or superuser or createdb or create_role:
            raise RuntimeError('Fresh synthetic database must be owned by its restricted runtime role')
        cursor.execute('SELECT has_schema_privilege(%s, %s, %s)', (os.environ['ODOO_POSTGRES_USER'], 'public', 'CREATE'))
        if not cursor.fetchone()[0]:
            raise RuntimeError('Runtime database schema CREATE ownership is not established')
print('Created role LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE and database owned by bootstrap role')
