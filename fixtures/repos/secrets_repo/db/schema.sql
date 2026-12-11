-- connection: postgresql://leave_app:FakePassw0rd-123@db.example.invalid:5432/leave
CREATE TABLE accounts (
    id INTEGER PRIMARY KEY,
    email VARCHAR(120) NOT NULL UNIQUE
);
