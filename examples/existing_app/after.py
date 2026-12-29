from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8080/v1", api_key="not-needed")


def reply(question: str) -> str | None:
    answer = client.chat.completions.create(
        model="fast",
        messages=[{"role": "user", "content": question}],
    )
    return answer.choices[0].message.content


if __name__ == "__main__":
    print(reply("Where is my refund?"))
