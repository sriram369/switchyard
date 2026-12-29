from openai import OpenAI

client = OpenAI()


def reply(question: str) -> str | None:
    answer = client.chat.completions.create(
        model="gpt-6-luna",
        messages=[{"role": "user", "content": question}],
    )
    return answer.choices[0].message.content


if __name__ == "__main__":
    print(reply("Where is my refund?"))
