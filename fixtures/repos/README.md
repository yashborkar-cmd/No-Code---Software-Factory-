# Sample repositories for M03

Small projects used by the onboarding tests. Not runnable apps in every case; they exist
to be detected, indexed and analysed.

| Folder | Language | Framework | Notes |
|---|---|---|---|
| `python_fastapi` | python | fastapi | SQLAlchemy models, routers, pytest tests |
| `node_express` | node | express | JavaScript and TypeScript, Prisma schema, jest |
| `java_spring` | java | spring-boot | Maven, JPA entities, `@GetMapping` routes |
| `csharp_aspnet` | csharp | aspnet-core | EF Core `DbSet`s, `[HttpGet]` routes, xunit |
| `secrets_repo` | python | none | three FAKE secrets: API key in source, password in config, connection string in a schema file |

Every secret in this folder is a fake value made for tests.
