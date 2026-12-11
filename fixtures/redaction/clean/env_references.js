const apiKey = process.env.LLM_API_KEY;
const token = process.env["GITHUB_TOKEN"];
const password = `${DB_PASSWORD}`;
module.exports = { apiKey, token, password };
