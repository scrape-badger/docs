"""Run: python3 scripts/test_spec_docs.py"""

import json
import unittest

import spec_docs as sd

ASYNC = {"name": "async", "in": "query", "schema": {}, "x-scrapebadger-async": True}


def operation(tag, summary, *names):
    parameters = [{"name": name, "in": "query", "schema": {"type": "string"}} for name in names]
    answers = {"200": {"description": "ok"}, "202": {"description": "still running"}}
    return {"tags": [tag], "summary": summary, "parameters": [*parameters, ASYNC], "responses": answers}


class SpecDocs(unittest.TestCase):
    def after(self, path, item):
        """{file name: content} of what changes when the API has ``item`` at ``path``."""
        files = sd.read_files()
        spec = sd.merged(files)
        spec["paths"][path] = item
        out = sd.outputs(spec, files, sd.read_pages())
        return {
            str(file.relative_to(sd.ROOT)): content.decode()
            for file, content in out.items()
            if not file.exists() or file.read_bytes() != content
        }

    def test_new_endpoint(self):
        out = self.after("/v1/youtube/videos/{video_id}/zz", {"get": operation("YouTube", "Zz (new)", "q")})
        page = "api-reference/endpoint/youtube/zz"
        self.assertEqual(set(out), {f"{page}.mdx", "openapi-youtube.json", "docs.json"})
        self.assertIn('title: "Zz"\nopenapi: "GET /v1/youtube/videos/{video_id}/zz"\n', out[f"{page}.mdx"])
        added = json.loads(out["openapi-youtube.json"])["paths"]["/v1/youtube/videos/{video_id}/zz"]["get"]
        self.assertEqual([p["name"] for p in added["parameters"]], ["q"])
        self.assertEqual(list(added["responses"]), ["200"])

    def test_new_api(self):
        out = self.after("/v1/zz/search", {"get": operation("Zz", "Search")})
        self.assertEqual(set(out), {"api-reference/endpoint/zz/search.mdx", "openapi-zz.json", "docs.json"})
        site = json.loads(out["docs.json"])
        self.assertIn("openapi-zz.json", site["api"]["openapi"])
        self.assertEqual(
            site["navigation"]["tabs"][-1]["groups"][0]["pages"], ["api-reference/endpoint/zz/search"]
        )

    def test_parameters_follow_and_texts_stay(self):
        path = "/v1/zillow/autocomplete"
        old = sd.read_files()[sd.ROOT / "openapi-zillow.json"]["paths"][path]["get"]
        out = self.after(path, {"get": operation("Zillow", "Other text", "query", "zz")})
        self.assertEqual(set(out), {"openapi-zillow.json"})
        new = json.loads(out["openapi-zillow.json"])["paths"][path]["get"]
        self.assertEqual([p["name"] for p in new["parameters"]], ["query", "zz"])
        self.assertEqual(new["parameters"][0], old["parameters"][0])
        self.assertEqual((new["summary"], new["responses"]), (old["summary"], old["responses"]))

    def test_left_out(self):
        self.assertEqual(self.after("/v1/zz/health", {"get": operation("Zz", "Health")}), {})


if __name__ == "__main__":
    unittest.main()
