from openai import OpenAI

schema = {
    "type": "object",
    "properties": {
        "line1": {"type": "string"},
        "line2": {"type": "string"},
        "line3": {"type": "string"},
    },
    "required": ["line1", "line2", "line3"],
}
subjects = [
    "firetrucks",
    "zucchini",
    "Carl Sagan",
    "Beef Wellington",
    "trigonometry",
    "healthy diets",
]

llama = "http://localhost:8080/v1"
client = OpenAI(api_key="None", base_url=llama)
model = "None"
history = [
    {
        "role": "system",
        "content": "You are an AI that writes paragraps split into three JSON values.",
    }
]
for subject in subjects:
    history.append(
        {"role": "user", "content": f"write a witty remark about {subject}"}
    )
    completion = client.chat.completions.create(
        model=model, messages=history, extra_body={"json_schema": schema}
    )
    result = completion.choices[0].message.content.strip()
    print(result)
    print("###")
    history.append({"role": "assistant", "content": result})
