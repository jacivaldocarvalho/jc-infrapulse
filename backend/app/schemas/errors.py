QUERY_VALIDATION_ERROR = {
    "description": "Query validation error or rejected query",
    "content": {
        "application/json": {
            "schema": {
                "anyOf": [
                    {"$ref": "#/components/schemas/HTTPValidationError"},
                    {
                        "type": "object",
                        "required": ["detail"],
                        "properties": {"detail": {"type": "string"}},
                    },
                ]
            }
        }
    },
}
